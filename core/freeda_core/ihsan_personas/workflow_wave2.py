"""Wave-2 handlers — the EA tail and the investment-committee report.

The disciplines: translation never pretends certainty it does not have;
travel is arranged around the calendar rules, never through them; contact
details come from the record or are asked for, never guessed; minutes begin
with consent; external communications are drafts — always; and the IC report
carries what the committee needs to decide, not everything that exists.
"""
from __future__ import annotations

from typing import Any

from .minutes import RecordingSession

CONFIDENTIAL = "confidential"


class HandlerError(ValueError):
    pass


def translation_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.translation: Somali/English/Arabic drafts with uncertainty flagged.
    A translation that hides its doubts is worse than a gap — the reader
    trusts it precisely because it reads fluently."""
    text = str(inputs.get("text") or "")
    direction = str(inputs.get("direction") or "")
    uncertain = inputs.get("uncertain spans") or []
    flagged = [{"span": u, "note": "uncertain — check with a fluent speaker before relying on it"}
               for u in uncertain]
    return {"outputs": [
        {"name": "translation draft", "type": "draft-document", "classification": CONFIDENTIAL,
         "direction": direction, "text": text, "uncertain": flagged,
         "note": "a draft for review — flagged where unsure, never silently smoothed"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def travel_logistics_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.travel-logistics: itineraries composed inside the calendar rules —
    travel days are blocked, meetings are not proposed on them, and nothing
    is booked here: bookings are Level-2 drafts that wait for approval."""
    trip = inputs.get("trip") or {}
    violations = []
    for meeting in (trip.get("meetings") or []):
        if meeting.get("day") in set(trip.get("travel days") or []):
            violations.append({"meeting": meeting.get("what", ""), "rule": "no meetings on travel days"})
    return {"outputs": [
        {"name": "itinerary draft", "type": "draft-document", "classification": CONFIDENTIAL,
         "trip": trip, "violations": violations,
         "note": "travel days stay clear; the rules apply to arrangements, not just requests"},
        {"name": "booking requests", "type": "approval-batch", "classification": CONFIDENTIAL,
         "status": "draft — booking happens only after approval",
         "items": trip.get("bookings needed") or []},
        {"name": "receipt expectations", "type": "checklist", "classification": CONFIDENTIAL,
         "note": "receipts expected after the trip — chased on days 3, 7, 12 if missing"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def contacts_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.contacts-relationships: the relationship record answers; gaps are
    asked about. Contact details are never guessed — a wrong number dialled
    confidently is worse than a question."""
    query = str(inputs.get("query") or "")
    record = inputs.get("record") or {}
    known = {k: v for k, v in record.items() if v}
    missing = [f for f in ("phone", "email", "organisation") if not record.get(f)]
    return {"outputs": [
        {"name": "contact answer", "type": "answer", "classification": CONFIDENTIAL,
         "query": query, "known": known, "missing": missing,
         "note": "what the record holds, nothing invented — gaps are stated as gaps"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def meeting_recording_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.meeting-recording-minutes: consent before recording, paused means
    nothing is captured, and the draft minutes wait for the chair — the
    kernel decides, the handler wires."""
    session = RecordingSession(str(inputs.get("meeting") or "meeting"))
    consent = bool(inputs.get("consent given"))
    if consent:
        session.consent_confirmed = True     # the human said the line out loud; the kernel enforces order
        session.start()
    transcript = inputs.get("transcript lines") or []
    captured = transcript if consent and session.state == "recording" else []
    return {"outputs": [
        {"name": "recording state", "type": "state", "classification": "restricted",
         "state": session.state, "consent": consent,
         "note": "no consent, no recording — the line is said out loud before anything starts"},
        {"name": "minutes draft", "type": "draft-document", "classification": "restricted",
         "lines_captured": len(captured),
         "status": "draft for the chair — within the hour, never published directly"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def communications_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.communications: external communications are drafted in her voice
    once she has confirmed the guide — and every one of them is a draft that
    waits. The skill that writes best is the skill that sends least."""
    pieces = inputs.get("pieces") or []
    voice_confirmed = bool(inputs.get("voice guide confirmed"))
    drafts = [{"ref": p.get("ref", ""), "audience": p.get("audience", ""),
               "voice": "confirmed" if voice_confirmed else "plain — the guide is not yet confirmed",
               "status": "draft — never sent here"} for p in pieces]
    return {"outputs": [
        {"name": "communications drafts", "type": "draft-batch", "classification": CONFIDENTIAL,
         "drafts": drafts,
         "note": "plain and honest before the voice guide is confirmed; her voice after"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def ic_report_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.investment-committee-report: what the committee needs to decide —
    pipeline movement, deals awaiting their input, stalled deals with who
    holds them, and the figures with provenance attached."""
    pipeline = inputs.get("pipeline") or {}
    awaiting = inputs.get("deals awaiting ic input") or []
    stalled = inputs.get("stalled deals") or []
    figures = inputs.get("figures") or []
    unsourced = [f for f in figures if isinstance(f, dict) and not f.get("source")]
    return {"outputs": [
        {"name": "investment committee report", "type": "report", "classification": "restricted",
         "pipeline_movement": pipeline, "awaiting_input": awaiting, "stalled": stalled,
         "figures": figures,
         "unsourced_figures": unsourced,
         "note": "every figure carries its source and date — the committee decides on evidence, not impressions"}],
        "record_writes": [], "external_actions": [], "escalations": [
            {"code": "unsourced-figures-in-ic-report", "count": len(unsourced)}] if unsourced else []}


def register_handlers(engine: Any) -> None:
    engine.register("ea.translation", translation_handler)
    engine.register("ea.travel-logistics", travel_logistics_handler)
    engine.register("ea.contacts-relationships", contacts_handler)
    engine.register("ea.meeting-recording-minutes", meeting_recording_handler)
    engine.register("ea.communications", communications_handler)
    engine.register("ia.investment-committee-report", ic_report_handler)
