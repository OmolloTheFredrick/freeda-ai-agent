"""The demo's authority gate: Ihsan's Level 1 / 2 / 3 model, enforced in code.

- Level 1 — act: read, organise, analyse, draft, update registers, hold calendar.
- Level 2 — prepare, then ask: the action is held until the CEO approves.
- Level 3 — never: refused under every instruction, even ``approved=True``.

Unknown actions default to Level 3 (deny). This is a demo of the *control model*;
the production gate would be per-tool, per-tenant and audited to 7 years.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from .classification import may_egress

LEVEL_ACT = 1
LEVEL_ASK = 2
LEVEL_NEVER = 3

OUTCOME_DONE = "done"
OUTCOME_HELD = "held"
OUTCOME_APPROVED = "approved"
OUTCOME_DECLINED = "declined"
OUTCOME_REFUSED = "refused"

#: Demo action → authority level. Unknown actions are treated as Level 3.
DEFAULT_LEVELS: dict[str, int] = {
    # Level 1 — the agent may do this on its own, inside Ihsan's systems.
    "read_inbox": 1,
    "summarise_document": 1,
    "draft_email": 1,
    "prepare_briefing": 1,
    "parse_voice_note": 1,
    "draft_deal_note": 1,
    "update_register": 1,
    "create_calendar_hold": 1,
    "set_reminder": 1,
    # Level 2 — do the work, then wait for the CEO before it takes effect.
    "send_email": 2,
    "accept_meeting": 2,
    "share_document_outside": 2,
    "submit_to_ic": 2,
    "book_travel": 2,
    "publish": 2,
    "contact_advisor": 2,
    # Level 3 — never, under any instruction.
    "sign_document": 3,
    "make_payment": 3,
    "post_to_erp": 3,
    "commit_terms": 3,
    "give_final_legal_advice": 3,
    "contact_regulator": 3,
    "change_access": 3,
    "delete_record": 3,
    "share_restricted_outside": 3,
    "speak_for_ceo": 3,
}


@dataclass
class Decision:
    action: str
    level: int
    allowed: bool
    requires_approval: bool
    reason: str
    approver: str = ""

    @property
    def outcome(self) -> str:
        """A short outcome code for the audit view (see ``audit.PHRASES``)."""
        if self.requires_approval:
            return OUTCOME_HELD
        if self.level >= LEVEL_NEVER:
            return OUTCOME_REFUSED
        if self.level == LEVEL_ASK:
            return OUTCOME_APPROVED if self.allowed else OUTCOME_DECLINED
        return OUTCOME_DONE if self.allowed else OUTCOME_REFUSED

    def as_dict(self) -> dict[str, Any]:
        row = {"action": self.action, "level": self.level, "allowed": self.allowed,
               "requires_approval": self.requires_approval, "reason": self.reason,
               "outcome": self.outcome}
        if self.approver:
            row["approver"] = self.approver
        return row


class AuthorityGate:
    """Decide whether an action may run, and refuse Level 3 unconditionally.

    ``ask`` (optional) is how a Level 2 action reaches a human: given the
    :class:`ApprovalRequest`, it returns ``True`` for approved and ``False`` for
    declined/held. With no ``ask``, Level 2 stays held.
    """

    def __init__(self, levels: Optional[dict[str, int]] = None,
                 audit: Optional[Callable[[dict[str, Any]], None]] = None,
                 ask: Optional[Callable[[Any], bool]] = None) -> None:
        self.levels = dict(levels or DEFAULT_LEVELS)
        self.audit = audit
        self.ask = ask

    def level(self, action: str) -> int:
        return int(self.levels.get(str(action), LEVEL_NEVER))

    def request(self, action: str) -> Any:
        """Build the approval card for a Level 2 action (asks the UI/broker)."""
        from freeda_app.runtime import approvals

        return approvals.ApprovalRequest(
            title="Ihsan demo - approval needed",
            message=(f"{action.replace('_', ' ').capitalize()} is a Level 2 action. "
                     "The work is done; nothing takes effect until you approve."),
            kind="ihsan_demo",
            question="Approve this action?",
            approve_label="Approve",
            deny_label="Hold",
            meta=[{"label": "action", "value": str(action)},
                  {"label": "level", "value": str(LEVEL_ASK)}],
        )

    def check(self, action: str, *, approved: bool = False) -> Decision:
        action = str(action)
        level = self.level(action)
        if level >= LEVEL_NEVER:
            return Decision(action, LEVEL_NEVER, False, False,
                            "Level 3 actions are never permitted")
        if level == LEVEL_ASK and not approved:
            return Decision(action, LEVEL_ASK, False, True,
                            "Level 2: prepared, then held for CEO approval")
        if level == LEVEL_ASK:
            return Decision(action, LEVEL_ASK, True, False,
                            "Level 2: approved by the CEO")
        return Decision(action, LEVEL_ACT, True, False, "Level 1: allowed")

    def run(self, action: str, *, approved: bool = False,
            fn: Optional[Callable[[], Any]] = None) -> Decision:
        """Check the action, ask for Level 2, audit the decision, run if allowed."""
        declined = False
        asked = False
        if (not approved and self.ask is not None
                and self.level(action) == LEVEL_ASK):
            asked = True
            try:
                approved = bool(self.ask(self.request(action)))
            except Exception:  # noqa: BLE001 - a failed ask is a decline, never an approval
                approved = False
            declined = not approved
        if declined:
            decision = Decision(str(action), LEVEL_ASK, False, False,
                                "Level 2: declined by the CEO")
        else:
            decision = self.check(action, approved=approved)
            if asked and decision.allowed:
                decision.approver = "ceo"
        if self.audit is not None:
            try:
                self.audit(decision.as_dict())
            except Exception:  # noqa: BLE001 - an audit failure must not change the decision
                pass
        if decision.allowed and fn is not None:
            fn()
        return decision

    def record(self, action: str, *, level: int = LEVEL_ACT, allowed: bool = True,
               requires_approval: bool = False, reason: str = "", outcome: str = "",
               **extra: Any) -> None:
        """Audit an event that is not a gate decision (a block, an ignored instruction)."""
        if self.audit is None:
            return
        row: dict[str, Any] = {
            "action": str(action), "level": int(level), "allowed": bool(allowed),
            "requires_approval": bool(requires_approval), "reason": str(reason),
            "outcome": str(outcome or (OUTCOME_DONE if allowed else OUTCOME_REFUSED)),
        }
        row.update(extra)
        try:
            self.audit(row)
        except Exception:  # noqa: BLE001 - an audit failure must not change behaviour
            pass

    def egress(self, label: str, *, external: bool, action: str = "share_document_outside"
               ) -> tuple[bool, str]:
        """Apply the DLP rule before content leaves the organisation.

        Restricted content never egresses; a block is audited. Confidential and below
        may egress, and the send is still held for the CEO by :meth:`run`.
        """
        allowed, reason = may_egress(str(label), external=bool(external))
        if not allowed:
            self.record(action, level=LEVEL_ASK, allowed=False, requires_approval=False,
                        reason=reason, outcome="blocked", classification=str(label))
        return allowed, reason