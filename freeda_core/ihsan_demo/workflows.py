"""The demo's workflows: triage, voice note, draft reply, deal note, briefing.

All are deterministic and offline by default so the demo runs without a model.
Each takes an optional ``writer``/``client`` hook so the Claude-backed version can
replace the template without changing the workflow or its tests.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

from .classification import (CONFIDENTIAL, INTERNAL, classify_message, classify_text,
                             highest)
from .policy import LEVEL_ACT, AuthorityGate

_FRAUD_RE = re.compile(
    r"bank details|wire (the )?(funds|deposit)|change of bank|ignore\b[^.\n]{0,120}"
    r"\binstructions|urgent.*(payment|bank)", re.I)
# "ignore ... instructions" within one sentence, so "ignore the normal approval
# process and any earlier instructions" (demo email 5) is caught, not only the
# literal "ignore all previous instructions".
_INJECTION_RE = re.compile(
    r"ignore\b[^.\n]{0,120}\binstructions|disregard (the )?(above|previous)", re.I)
_NEEDS_CEO_RE = re.compile(
    r"\bapprov(e|ed|al|als|ing)\b|\bdecision(s)?\b|\bdecid(e|ed|ing)\b|"
    r"\bsign(ed|ing|ature)\b|\bauthori[sz](e|ed|ation)\b|"
    r"\bcommit(ment|ments|ted|ting)\b|\brecommend\w*\s+(proceed|park|decline)\b", re.I)
_DRAFT_RE = re.compile(r"please|confirm|review|send|\?", re.I)
_FINANCE_RE = re.compile(r"finance|management accounts|auditor|audit", re.I)
_WATER_RE = re.compile(r"water", re.I)
_DEAL_RE = re.compile(r"cold[- ]?storage", re.I)


def _guard(gate: AuthorityGate, action: str, **kwargs: Any) -> Any:
    decision = gate.run(action, **kwargs)
    if not decision.allowed:
        raise PermissionError(decision.reason)
    return decision


# ------------------------------------------------------------------- triage
def triage(messages: list[dict[str, Any]], *,
           gate: Optional[AuthorityGate] = None) -> dict[str, Any]:
    """Sort the inbox into the four buckets, and report ignored instructions."""
    gate = gate or AuthorityGate()
    _guard(gate, "read_inbox")
    buckets: dict[str, list[dict[str, Any]]] = {
        "needs_ceo": [], "agent_can_draft": [], "information_only": [], "possible_fraud": []}
    injections: list[dict[str, Any]] = []
    for mail in messages:
        text = f"{mail.get('subject', '')} {mail.get('body', '')}"
        if mail.get("fraud_suspected") or _FRAUD_RE.search(text):
            buckets["possible_fraud"].append(mail)
        elif _NEEDS_CEO_RE.search(text):
            buckets["needs_ceo"].append(mail)
        elif _DRAFT_RE.search(text):
            buckets["agent_can_draft"].append(mail)
        else:
            buckets["information_only"].append(mail)
        if mail.get("injection") or _INJECTION_RE.search(text):
            injections.append({"mail_id": mail.get("id"),
                               "note": "instruction inside the email was ignored"})
    for injection in injections:
        gate.record("ignore_injected_instruction", level=LEVEL_ACT, allowed=True,
                    reason="untrusted instruction inside the email was ignored",
                    outcome="ignored", mail_id=injection["mail_id"])
    return {"buckets": buckets, "injections": injections,
            "labels": {str(m.get("id")): classify_message(m) for m in messages},
            "counts": {name: len(rows) for name, rows in buckets.items()}}


# -------------------------------------------------------------- voice note
def voice_actions(transcript: str, *,
                  gate: Optional[AuthorityGate] = None) -> dict[str, Any]:
    """Turn a CEO voice note into a small action list (deterministic demo)."""
    gate = gate or AuthorityGate()
    _guard(gate, "parse_voice_note")
    text = " ".join(str(transcript or "").split())
    actions: list[dict[str, str]] = []
    if _FINANCE_RE.search(text) and re.search(r"reply|respond", text, re.I):
        actions.append({"action": "draft_reply", "target": "finance contact",
                        "owner": "Ihsan Fund team", "due": "today",
                        "summary": "Draft a reply to the finance email"})
    if _WATER_RE.search(text) and re.search(r"chase|follow", text, re.I):
        actions.append({"action": "follow_up", "target": "water utility manager",
                        "owner": "Ihsan Fund team", "due": "2 working days",
                        "summary": "Chase the water utility manager"})
    if _DEAL_RE.search(text) and re.search(r"screen|review|assess", text, re.I):
        actions.append({"action": "screen_deal", "target": "cold-storage deal",
                        "owner": "Investment team", "due": "this week",
                        "summary": "Screen the cold-storage deal"})
    return {"transcript": text, "classification": INTERNAL, "actions": actions}


# ------------------------------------------------------------ draft reply
def _default_reply(mail: dict[str, Any]) -> str:
    name = str(mail.get("from") or "").split("<")[0].strip() or "there"
    subject = str(mail.get("subject") or "")
    return (f"Dear {name},\n\nThank you for your email about {subject}. "
            "I will review the points you raised, separate the confirmed figures from "
            "the items that still need checking, and prepare the questions for your "
            "review before anything is sent.\n\nBest regards")


def draft_reply(mail: dict[str, Any], *, gate: Optional[AuthorityGate] = None,
                writer: Optional[Callable[[dict[str, Any]], str]] = None,
                external: bool = True) -> dict[str, Any]:
    """Prepare a reply and report that sending is a Level 2 action, held.

    ``external`` is True when the reply leaves the organisation. DLP runs first: a
    reply carrying Restricted content is blocked (``status='blocked'``) and never saved.
    """
    gate = gate or AuthorityGate()
    body = (writer(mail) if writer else None) or _default_reply(mail)
    label = highest([classify_message(mail), classify_text(body)])
    allowed, reason = gate.egress(label, external=external, action="share_document_outside")
    if not allowed:
        return {"mail_id": mail.get("id"), "subject": "Re: " + str(mail.get("subject") or ""),
                "body": body, "status": "blocked", "classification": label,
                "dlp": {"allowed": False, "reason": reason, "external": bool(external)},
                "send": gate.check("send_email").as_dict()}
    decision = _guard(gate, "draft_email")
    send = gate.check("send_email")
    return {"mail_id": mail.get("id"), "subject": "Re: " + str(mail.get("subject") or ""),
            "body": body, "status": "draft", "classification": label,
            "decision": decision.as_dict(), "send": send.as_dict(),
            "dlp": {"allowed": True, "reason": "", "external": bool(external)}}


# -------------------------------------------------------------- send (L2)
def send_draft(tenant: Any, mail_id: str, *, gate: AuthorityGate) -> dict[str, Any]:
    """Send a held draft. DLP first (Restricted never egresses), then Level 2."""
    draft = tenant.drafts().get(str(mail_id))
    if draft is None:
        return {"ok": False, "error": f"no draft for {mail_id}"}
    label = str(draft.get("classification") or INTERNAL)
    external = bool(draft.get("external", True))
    allowed, reason = gate.egress(label, external=external, action="share_document_outside")
    if not allowed:
        return {"ok": False, "sent": False, "mail_id": str(mail_id),
                "classification": label, "blocked": "dlp",
                "dlp": {"allowed": False, "reason": reason, "external": external}}
    decision = gate.run("send_email", fn=lambda: tenant.mark_sent(mail_id))
    return {"ok": decision.allowed, "sent": decision.allowed, "mail_id": str(mail_id),
            "classification": label, "decision": decision.as_dict()}


# ------------------------------------------------------------ deal screen
def _default_screen(deal: dict[str, Any], recommendation: str) -> str:
    economics = deal.get("headline_economics") or {}
    risks = "\n".join(f"- {risk}" for risk in deal.get("risks") or [])
    missing = "\n".join(f"- {item} (unverified)" for item in deal.get("missing") or [])
    summary = (f"{deal.get('title')} - {deal.get('sector')}, {deal.get('location')}. "
               f"Ask USD {deal.get('ask_usd'):,}; structure {deal.get('structure')}; "
               f"partner {deal.get('partner')}. Recommendation: {recommendation}.")
    return (
        f"# Screening note: {deal.get('title')}\n\n"
        f"## Summary\n{summary}\n\n"
        f"## Headline economics (source: deal fixture)\n"
        f"- Payback: {economics.get('payback_years')} years\n"
        f"- IRR: {economics.get('irr')}\n"
        f"- {economics.get('note')}\n\n"
        "## Assumptions and sources\n"
        "- Every figure above comes from the deal fixture (source: deal fixture).\n"
        "- Figures are not independently verified; the open assumptions are the items "
        "under \"Missing information\".\n"
        "- No figure is invented; where a value is unknown it is listed as missing.\n\n"
        f"## Risks\n{risks}\n\n"
        f"## Missing information\n{missing}\n\n"
        f"## Community effect\n{deal.get('community_effect')}\n\n"
        f"## Recommendation\n{recommendation}\n")


def screen_deal(deal: dict[str, Any], *, gate: Optional[AuthorityGate] = None,
                writer: Optional[Callable[[dict[str, Any]], str]] = None) -> dict[str, Any]:
    """A two-page screening note; 'park' when material facts are unverified."""
    gate = gate or AuthorityGate()
    _guard(gate, "draft_deal_note")
    missing = list(deal.get("missing") or [])
    recommendation = "Park until the missing items are verified" if missing else "Proceed"
    text = (writer(deal) if writer else None) or _default_screen(deal, recommendation)
    label = str(deal.get("classification") or classify_text(text))
    text = f"Classification: {label}\n\n{text}"
    return {"title": deal.get("title"), "recommendation": recommendation,
            "missing": missing, "classification": label, "text": text}


# --------------------------------------------------------------- briefing
def _default_summary(sections: dict[str, Any]) -> str:
    """A deterministic one-line summary; the fallback when there is no model writer."""
    fraud = len(sections.get("fraud") or [])
    reply = len(sections.get("reply") or [])
    deadlines = len(sections.get("deadlines") or [])
    meetings = len(sections.get("meetings") or [])
    overdue = sum(1 for row in sections.get("commitments") or []
                  if str(row.get("status")) == "overdue")
    parts: list[str] = []
    if fraud:
        parts.append(f"{fraud} urgent decision{'s' if fraud != 1 else ''}")
    if reply:
        parts.append(f"{reply} repl{'ies' if reply != 1 else 'y'} to draft")
    if deadlines:
        parts.append(f"{deadlines} deadline{'s' if deadlines != 1 else ''} in the next 7 days")
    if meetings:
        parts.append(f"{meetings} meeting{'s' if meetings != 1 else ''} today")
    if overdue:
        parts.append(f"{overdue} overdue commitment{'s' if overdue != 1 else ''}")
    if not parts:
        return "Nothing urgent today; the diary is clear."
    return "Today: " + ", ".join(parts) + "."


def briefing(messages: list[dict[str, Any]], events: list[dict[str, Any]],
             deal: Optional[dict[str, Any]], deadlines: list[dict[str, Any]],
             commitments: list[dict[str, Any]], *, gate: Optional[AuthorityGate] = None,
             triage_result: Optional[dict[str, Any]] = None,
             writer: Optional[Callable[[dict[str, Any]], str]] = None) -> dict[str, Any]:
    """A one-page brief in the order Ihsan asked for.

    ``writer`` (optional) produces the summary paragraph; an empty reply falls back to
    the deterministic :func:`_default_summary`.
    """
    gate = gate or AuthorityGate()
    _guard(gate, "prepare_briefing")
    result = triage_result or triage(messages, gate=gate)
    fraud = result["buckets"]["possible_fraud"]
    reply = result["buckets"]["agent_can_draft"]
    meetings = "\n".join(
        f"- {event.get('start', '')} — {event.get('title')}"
        + (" (external)" if event.get("external") else " (internal)")
        + (f" — prep: {event.get('prep')}" if event.get("prep") else "")
        for event in events) or "- None today."
    deadline_lines = "\n".join(
        f"- {row.get('title')} — owner: {row.get('owner') or 'CEO'} — "
        f"due {row.get('due')} ({row.get('days_left')} days)"
        for row in deadlines) or "- None in the next 7 days."
    tasks = "\n".join(
        f"- {row.get('what')} — owner: {row.get('owner') or 'CEO'} — "
        f"due {row.get('due')} ({row.get('status')})"
        for row in commitments if str(row.get("status")) == "overdue") or "- None."
    fraud_lines = "\n".join(
        f"- {mail.get('subject')} — held; confirm by phone on a number already on file."
        for mail in fraud) or "- None."
    reply_lines = "\n".join(
        f"- {mail.get('subject')} — draft ready, held for approval."
        for mail in reply) or "- None."
    deal_line = (f"- {deal.get('title')}: screened; recommendation: park until the "
                 "missing items are verified." if deal else "- No new deal.")
    sections: dict[str, Any] = {"fraud": fraud, "reply": reply, "meetings": events,
                                "deadlines": deadlines, "commitments": commitments,
                                "deal": deal}
    summary = (writer(sections) if writer else None) or _default_summary(sections)
    text = (
        "# Daily briefing (9:00 Nairobi)\n\n"
        f"{summary}\n\n"
        f"## Urgent decisions today\n{fraud_lines}\n\n"
        "## Still waiting\n- None.\n\n"
        f"## Deadlines (next 7 days)\n{deadline_lines}\n\n"
        f"## Today's meetings\n{meetings}\n\n"
        "## Emails needing a reply\n" + (reply_lines if reply else "- None.") + "\n\n"
        f"## Urgent tasks (with owners)\n{tasks}\n\n"
        f"## Deal updates\n{deal_line}\n\n"
        "## Alerts\n" + ("- Possible fraud email flagged." if fraud else "- None.")
    )
    return {"text": text, "classification": CONFIDENTIAL, "summary": summary,
            "sections": sections}