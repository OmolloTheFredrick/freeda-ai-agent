"""EA skills, second batch — calendar management, meeting preparation,
meeting setup by voice, commitments, weekly look-ahead.

These handlers compose the kernels rather than reimplementing them: calendar
rules decide what times are offerable, the voice loop decides what is
actionable, the chase schedule is the escalation engine's. What the handlers
own is the skill-specific shape of the outputs.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .calendar_rules import CalendarRules, find_slots, slot_violations
from .meeting_setup import MeetingSetup
from .voice_loop import HeardName

CONFIDENTIAL = "confidential"
OFFICE_OF_THE_CEO = "Office of the CEO, Ihsan Fund"
AGENT_ADDRESS = "ihsan@ihsanfund.org"


def calendar_management_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.calendar-management: assess first — needs the CEO, handled another
    way, or declined — recommend, never decide. Slots validated by the rules
    engine; external requests stay tentative."""
    request = inputs.get("meeting request") or {}
    rules: CalendarRules = context.get("calendar_rules") or CalendarRules()
    day = request.get("day") if isinstance(request, dict) else None
    violations = []
    if day and isinstance(day, date):
        violations = slot_violations(day, request.get("start"), request.get("end"), rules)
    assessment = inputs.get("assessment") or "needs-ceo"  # needs-ceo | handled-otherwise | decline
    tentative = bool(request.get("external", True)) if isinstance(request, dict) else True
    return {"outputs": [
        {"name": "calendar proposal/update", "type": "calendar-update", "classification": CONFIDENTIAL,
         "assessment": assessment,
         "recommendation": str(inputs.get("recommendation") or ""),
         "rule_violations": violations,
         "tentative": tentative,   # external requests are never firm until she approves
         "note": "the agent recommends; the CEO decides"},
        {"name": "meeting reply draft", "type": "draft-email", "classification": CONFIDENTIAL,
         "text": str(inputs.get("reply draft") or ""),
         "note": "drafted for approval — nothing sends from here"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def meeting_setup_by_voice_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.meeting-setup-by-voice: repeat back and wait; then 2–3 rule-following
    times, a held slot, and a draft in Meeting times to approve. Sent from the
    agent address as Office of the CEO — after approval, never before."""
    setup: MeetingSetup = context.get("meeting_setup") or MeetingSetup()
    transcript = str(inputs.get("voice note") or "")
    names = [HeardName(as_heard=n, kind="person") for n in (inputs.get("names heard") or [])]
    result = setup.intake(str(inputs.get("request id") or "voice-1"), transcript, names,
                          when=str(inputs.get("when") or ""), purpose=str(inputs.get("purpose") or ""))
    if result.state == "needs-confirmation":
        return {"outputs": [
            {"name": "meeting request email", "type": "repeat-back", "classification": CONFIDENTIAL,
             "state": "needs-confirmation",
             "note": "confirm or correct before anything is drafted"}],
            "record_writes": [], "external_actions": [], "escalations": []}
    rules: CalendarRules = context.get("calendar_rules") or CalendarRules()
    day = inputs.get("proposed day")
    slots = find_slots(day, int(inputs.get("duration minutes") or 30), rules) if isinstance(day, date) else []
    draft = dict(result.draft or {})
    draft["offered_times"] = [f"{s[0].isoformat()}–{s[1].isoformat()}" for s in slots]
    draft["from_address"] = AGENT_ADDRESS
    draft["signature"] = OFFICE_OF_THE_CEO
    draft["undo_seconds"] = 15
    return {"outputs": [
        {"name": "meeting request email", "type": "draft-email", "classification": CONFIDENTIAL,
         "draft": draft, "state": "awaiting-ceo-approval",
         "note": "in Meeting times to approve — Approve and send, Edit or Reject"},
        {"name": "booked meeting with briefing note", "type": "calendar-hold",
         "classification": CONFIDENTIAL, "held": bool(slots),
         "note": "held tentatively until she approves"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def meeting_preparation_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.meeting-preparation: the one-page brief — attendees researched, past
    correspondence pulled, what she wants, what they likely want, risks,
    documents to read."""
    text = (f"# Meeting brief — {inputs.get('meeting') or ''}\n\n"
            "## Attendees\n" + "\n".join(f"- {a}" for a in (inputs.get("attendees") or [])) +
            "\n\n## What the CEO wants\n" + str(inputs.get("ceo wants") or "not yet stated") +
            "\n\n## What they likely want\n" + str(inputs.get("their likely wants") or "not yet assessed") +
            "\n\n## Open items\n" + "\n".join(f"- {i}" for i in (inputs.get("open items") or [])) +
            "\n\n## Risks\n" + "\n".join(f"- {r}" for r in (inputs.get("risks") or [])) +
            "\n\n## Documents to read\n" + "\n".join(f"- {d}" for d in (inputs.get("documents to read") or [])))
    return {"outputs": [
        {"name": "one-page meeting brief", "type": "brief", "classification": CONFIDENTIAL,
         "text": text, "attendee_research": inputs.get("attendee research") or {},
         "past_correspondence": inputs.get("past correspondence") or []}],
        "record_writes": [], "external_actions": [], "escalations": []}


def commitments_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.commitments-follow-ups: log who owes what by when; remind the owner
    before the date; follow up externally after 2–3 then 4–5 working days,
    then escalate — chases are drafts, never direct sends."""
    commitments = inputs.get("commitments") or []
    today = inputs.get("today") or date.today()
    rows, chasers = [], []
    for c in commitments:
        owed_by = c.get("owed_by", "")
        due = c.get("due")
        rows.append({"what": c.get("what", ""), "owed_by": owed_by, "due": str(due or ""),
                     "direction": c.get("direction", "they-owe-her")})
        if isinstance(due, date) and due < today:
            chasers.append({"to": owed_by, "what": c.get("what", ""),
                            "schedule": "2-3 working days, then 4-5, then escalate",
                            "approval_gated": True})
    return {"outputs": [
        {"name": "commitments log update", "type": "log", "classification": CONFIDENTIAL,
         "commitments": rows},
        {"name": "chaser drafts", "type": "drafts", "classification": CONFIDENTIAL,
         "drafts": chasers,
         "note": "every chaser is approved by the CEO first — nothing sends directly"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def weekly_look_ahead_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.weekly-look-ahead: meetings and their preparation, deadlines, travel,
    decisions due, open commitments, anything needing early warning."""
    sections = {
        "key meetings": inputs.get("key meetings") or [],
        "preparation needed": inputs.get("preparation needed") or [],
        "deadlines": inputs.get("deadlines") or [],
        "travel": inputs.get("travel") or [],
        "decisions due": inputs.get("decisions due") or [],
        "open commitments": inputs.get("open commitments") or [],
        "early warnings": inputs.get("early warnings") or [],
    }
    text = "# The week ahead\n\n" + "\n".join(
        f"## {name.capitalize()}\n" + ("\n".join(f"- {i}" for i in rows) or "- nothing")
        for name, rows in sections.items())
    return {"outputs": [
        {"name": "weekly look-ahead section", "type": "briefing-section",
         "classification": CONFIDENTIAL, "text": text, "sections": sections}],
        "record_writes": [], "external_actions": [], "escalations": []}


def register_handlers(engine: Any) -> None:
    engine.register("ea.calendar-management", calendar_management_handler)
    engine.register("ea.meeting-setup-by-voice", meeting_setup_by_voice_handler)
    engine.register("ea.meeting-preparation", meeting_preparation_handler)
    engine.register("ea.commitments-follow-ups", commitments_handler)
    engine.register("ea.weekly-look-ahead", weekly_look_ahead_handler)
