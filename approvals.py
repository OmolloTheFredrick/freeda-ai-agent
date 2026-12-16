"""Reusable human-approval requests for tools that change things.

A tool that should not act on its own calls :func:`request_approval` and waits
for an answer. The request is presented by whichever UI is attached -- today
the workspace's approval card -- and the decision comes back as an
:class:`ApprovalDecision`.

The API is deliberately generic so new tools can reuse it without new UI:

    decision = request_approval(
        title="Freeda needs your approval",
        message="I want to save this skill draft.",
        code="1. ...\\n2. ...",
        meta=[{"label": "Skill", "value": "deploy-mac-mini"},
              {"label": "Scope", "value": "global"}],
        question="Do you want me to save this draft?",
        approve_label="Save draft",
        deny_label="Discard",
        kind="skill_draft",
        options=[{"id": "active", "label": "Save & activate"}],
    )
    if not decision.approved:
        return f"not saved: {decision.reason}"
    if decision.option == "active":
        ...  # the user picked the extra affirmative

Fallbacks, in order:

1. a registered UI sink (``set_sink``) that returns ``True`` if it displayed
   the request;
2. an interactive terminal, where the request is printed and answered with
   ``y``/``N``;
3. otherwise the request is **denied** -- never silently approved.

The broker lives in-process, so a UI sink and the tool that asks for approval
must run in the same Python process (they do: the workspace bridge and the
PyClaw tool loop share the Freeda process).
"""
from __future__ import annotations

import itertools
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

# How long a UI gets to answer before the request is treated as declined.
# Generous enough for a person to read the card, short enough that a closed
# window cannot wedge an agent turn forever.
DEFAULT_TIMEOUT = 300.0


@dataclass
class ApprovalRequest:
    """One question for the user, in the shape the approval card renders."""

    title: str = "Freeda needs your approval"
    message: str = ""
    code: str = ""
    meta: list[dict[str, str]] = field(default_factory=list)
    question: str = "Do you want me to proceed?"
    approve_label: str = "Approve"
    deny_label: str = "Deny"
    kind: str = "approval"
    id: str = ""
    # Extra affirmative choices rendered next to the approve button, e.g. a
    # "save and activate" variant. Each entry is ``{"id": ..., "label": ...}``.
    # Choosing one still counts as approved; ``ApprovalDecision.option`` says
    # which, so the caller can act differently from a plain approve.
    options: list[dict[str, str]] = field(default_factory=list)
    # Structured questions for the multi-field "question form" card (OpenCode's
    # ``question`` tool today, any tool tomorrow). One entry per field:
    #   {"key": "q0", "title": "Fruit", "description": "Which fruit?",
    #    "type": "string" | "multiselect" | ..., "multiple": bool,
    #    "options": [{"value": ..., "label": ..., "description": ...}],
    #    "custom": bool, "required": bool}
    # The card renders one control per field and returns the selected or typed
    # values on ``ApprovalDecision.answers``.
    fields: list[dict[str, Any]] = field(default_factory=list)

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "message": self.message,
            "code": self.code,
            "meta": [dict(row) for row in self.meta],
            "question": self.question,
            "approve_label": self.approve_label,
            "deny_label": self.deny_label,
            "options": [dict(row) for row in self.options],
            "fields": [dict(row) for row in self.fields],
        }


@dataclass
class ApprovalDecision:
    """The user's answer. Truthy when approved, so ``if decision:`` works."""

    approved: bool
    reason: str = ""
    source: str = "ui"
    # Which affirmative was chosen: "" for the default approve button, or the
    # ``id`` of one of the request's extras.
    option: str = ""
    # Values for a multi-field request (``ApprovalRequest.fields``), keyed by
    # field key. Empty for a plain approve/deny.
    answers: dict[str, Any] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.approved


class ApprovalBroker:
    """Tracks pending requests and routes decisions to the waiting caller."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sinks: list[Callable[[dict[str, Any]], bool]] = []
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._seq = itertools.count(1)
        self._closers: list[Callable[[str, str], None]] = []

    # -- wiring ------------------------------------------------------------
    def set_sink(self, fn: Callable[[dict[str, Any]], bool]) -> None:
        """Register a UI presenter. It must return True if it showed the card."""
        with self._lock:
            if fn not in self._sinks:
                self._sinks.append(fn)

    def clear_sink(self, fn: Optional[Callable[[dict[str, Any]], bool]] = None) -> None:
        """Remove one presenter, or every presenter when ``fn`` is omitted."""
        with self._lock:
            if fn is None:
                self._sinks.clear()
            else:
                self._sinks = [item for item in self._sinks if item is not fn]

    def has_sink(self) -> bool:
        with self._lock:
            return bool(self._sinks)

    def pending_count(self) -> int:
        """How many approval requests are awaiting an answer right now."""
        with self._lock:
            return len(self._pending)

    def on_close(self, fn: Callable[[str, str], None]) -> None:
        """Register ``fn(request_id, reason)``, told when a request is withdrawn."""
        with self._lock:
            if fn not in self._closers:
                self._closers.append(fn)

    def off_close(self, fn: Callable[[str, str], None]) -> None:
        with self._lock:
            self._closers = [item for item in self._closers if item is not fn]

    # -- request / resolve -------------------------------------------------
    def request(self, req: ApprovalRequest,
                timeout: float = DEFAULT_TIMEOUT) -> ApprovalDecision:
        if not req.id:
            req.id = f"ap-{next(self._seq)}-{int(time.time() * 1000)}"
        payload = req.payload()
        event = threading.Event()
        slot: dict[str, Any] = {"decision": None}
        with self._lock:
            self._pending[req.id] = (event, slot)
            sinks = list(self._sinks)

        delivered = False
        for sink in sinks:
            try:
                if sink(payload):
                    delivered = True
                    break
            except Exception:  # noqa: BLE001 - a broken UI must not approve
                continue

        if not delivered:
            with self._lock:
                self._pending.pop(req.id, None)
            return self._fallback(req)

        answered = event.wait(timeout)
        with self._lock:
            self._pending.pop(req.id, None)
        if not answered:
            return ApprovalDecision(
                False, "the request timed out before it was answered", "timeout"
            )
        decision = slot.get("decision")
        if isinstance(decision, ApprovalDecision):
            return decision
        return ApprovalDecision(False, "no decision was recorded", "ui")

    def resolve(self, request_id: str, approved: bool, reason: str = "",
                option: str = "",
                answers: Optional[dict[str, Any]] = None) -> bool:
        """Answer a pending request. Called from the UI bridge."""
        if not request_id:
            return False
        with self._lock:
            entry = self._pending.get(request_id)
        if not entry:
            return False
        event, slot = entry
        slot["decision"] = ApprovalDecision(
            bool(approved),
            reason or ("approved" if approved else "declined"),
            "ui",
            str(option or ""),
            dict(answers or {}),
        )
        event.set()
        return True

    def cancel(self, request_id: str, reason: str = "cancelled") -> bool:
        """Withdraw a pending request: deny it and tell the UI to close its card."""
        if not self.resolve(request_id, False, reason):
            return False
        slot = None
        with self._lock:
            entry = self._pending.get(request_id)
            closers = list(self._closers)
        if entry:
            slot = entry[1].get("decision")
            if isinstance(slot, ApprovalDecision):
                slot.source = "cancelled"
        for fn in closers:
            try:
                fn(request_id, reason)
            except Exception:  # noqa: BLE001 - a broken UI must not block cleanup
                continue
        return True

    def deny_all(self, reason: str = "cancelled") -> int:
        """Deny every pending request, e.g. when the UI goes away."""
        with self._lock:
            ids = list(self._pending)
        for request_id in ids:
            self.resolve(request_id, False, reason)
        return len(ids)

    # -- terminal fallback -------------------------------------------------
    def _fallback(self, req: ApprovalRequest) -> ApprovalDecision:
        stream = sys.stdin
        if stream is None or not stream.isatty():
            return ApprovalDecision(
                False,
                "no approval UI is available (open the Freeda workspace and try again)",
                "no-ui",
            )
        print("\n" + "=" * 64, file=sys.stderr)
        print(req.title, file=sys.stderr)
        if req.message:
            print(req.message, file=sys.stderr)
        if req.code:
            print("\n" + req.code, file=sys.stderr)
        for row in req.meta:
            print(f"  {row.get('label', '')}: {row.get('value', '')}", file=sys.stderr)
        fields = [fld for fld in req.fields if fld.get("key")]
        if fields:
            return self._fallback_fields(req, fields)
        options = [opt for opt in req.options if opt.get("id") and opt.get("label")]
        if options:
            print(f"  y) {req.approve_label}", file=sys.stderr)
            for idx, opt in enumerate(options, 1):
                print(f"  {idx}) {opt['label']}", file=sys.stderr)
            print(f"  N) {req.deny_label}", file=sys.stderr)
            prompt = f"{req.question} [y/#/N] "
        else:
            prompt = f"{req.question} [y/N] "
        try:
            answer = input(prompt).strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        option = ""
        if answer in {"y", "yes"}:
            approved = True
        elif options and answer.isdigit() and 1 <= int(answer) <= len(options):
            approved = True
            option = options[int(answer) - 1]["id"]
        else:
            approved = False
        return ApprovalDecision(
            approved,
            "approved at the terminal" if approved else "declined at the terminal",
            "terminal",
            option,
        )

    def _fallback_fields(self, req: ApprovalRequest,
                         fields: list[dict[str, Any]]) -> ApprovalDecision:
        """Collect answers for a multi-field request from the terminal."""
        answers: dict[str, Any] = {}
        for fld in fields:
            key = str(fld.get("key") or "")
            options = [opt for opt in (fld.get("options") or [])
                       if isinstance(opt, dict) and opt.get("value") is not None]
            print("\n" + str(fld.get("title") or key), file=sys.stderr)
            description = str(fld.get("description") or "")
            if description:
                print(description, file=sys.stderr)
            for idx, opt in enumerate(options, 1):
                label = str(opt.get("label") or opt.get("value"))
                print(f"  {idx}) {label}", file=sys.stderr)
            try:
                raw = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                raw = ""
            if not raw:
                continue
            if options and raw.isdigit() and 1 <= int(raw) <= len(options):
                value = str(options[int(raw) - 1]["value"])
            else:
                value = raw
            if fld.get("multiple") or fld.get("type") == "multiselect":
                answers[key] = [part.strip() for part in value.split(",") if part.strip()]
            else:
                answers[key] = value
        if answers:
            return ApprovalDecision(True, "answered at the terminal", "terminal", "",
                                    answers)
        return ApprovalDecision(False, "declined at the terminal", "terminal")


BROKER = ApprovalBroker()

# Module-level aliases: the broker is process-wide, like Freeda's tool catalog.
set_sink = BROKER.set_sink
clear_sink = BROKER.clear_sink
resolve = BROKER.resolve
deny_all = BROKER.deny_all
has_sink = BROKER.has_sink
cancel = BROKER.cancel
on_close = BROKER.on_close
off_close = BROKER.off_close


def request_approval(
    *,
    title: str = "Freeda needs your approval",
    message: str = "",
    code: str = "",
    meta: Optional[list[dict[str, str]]] = None,
    question: str = "Do you want me to proceed?",
    approve_label: str = "Approve",
    deny_label: str = "Deny",
    kind: str = "approval",
    options: Optional[list[dict[str, str]]] = None,
    fields: Optional[list[dict[str, Any]]] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> ApprovalDecision:
    """Ask the user to approve an action; returns their decision.

    ``options`` adds affirmative choices beyond the approve button, such as
    ``[{"id": "active", "label": "Save & activate"}]``; the chosen id comes back
    on ``ApprovalDecision.option``. ``fields`` turns the card into a question
    form and the typed/selected values come back on ``ApprovalDecision.answers``.
    """
    return BROKER.request(
        ApprovalRequest(
            title=title,
            message=message,
            code=code,
            meta=[dict(row) for row in (meta or [])],
            question=question,
            approve_label=approve_label,
            deny_label=deny_label,
            kind=kind,
            options=[dict(row) for row in (options or [])],
            fields=[dict(row) for row in (fields or [])],
        ),
        timeout=timeout,
    )