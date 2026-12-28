"""The EA second batch: kernel composition, recommendation-not-decision, gates."""
from datetime import date, time

from freeda_core.ihsan_personas.calendar_rules import CalendarRules
from freeda_core.ihsan_personas.workflow_operations_b import (
    calendar_management_handler, commitments_handler, meeting_preparation_handler,
    meeting_setup_by_voice_handler, weekly_look_ahead_handler,
)

MONDAY = date(2026, 1, 5)


def test_calendar_external_requests_stay_tentative():
    result = calendar_management_handler({
        "meeting request": {"day": MONDAY, "start": time(10), "end": time(11), "external": True}},
        {"calendar_rules": CalendarRules()})
    out = result["outputs"][0]
    assert out["tentative"] is True
    assert "recommends; the CEO decides" in out["note"]


def test_calendar_rule_violations_ride_the_proposal():
    rules = CalendarRules(travel_days={MONDAY})
    result = calendar_management_handler({
        "meeting request": {"day": MONDAY, "start": time(10), "end": time(11)}},
        {"calendar_rules": rules})
    assert any("travel" in v for v in result["outputs"][0]["rule_violations"])


def test_voice_meeting_setup_repeats_back_before_drafting():
    result = meeting_setup_by_voice_handler({
        "voice note": "set up a call with Ahmed Farah",
        "names heard": ["Ahmed Farah"]}, {})
    assert result["outputs"][0]["state"] == "needs-confirmation"


def test_voice_meeting_setup_nameless_proceeds_with_office_signature():
    result = meeting_setup_by_voice_handler({
        "voice note": "block time for the audit call",
        "proposed day": MONDAY, "duration minutes": 30}, {})
    out = result["outputs"][0]
    assert out["draft"]["signature"] == "Office of the CEO, Ihsan Fund"
    assert out["draft"]["from_address"] == "ihsan@ihsanfund.org"
    assert out["draft"]["undo_seconds"] == 15
    assert out["draft"]["needs_ceo_approval"] is True
    assert len(out["draft"]["offered_times"]) <= 3


def test_meeting_brief_has_the_fixed_shape():
    result = meeting_preparation_handler({
        "meeting": "Durdur quarterly", "attendees": ["CEO Durdur"],
        "ceo wants": "the Q4 figures", "risks": ["cash position"]}, {})
    text = result["outputs"][0]["text"]
    assert "## What the CEO wants" in text and "## Risks" in text
    assert "the Q4 figures" in text


def test_overdue_commitments_produce_gated_chasers():
    result = commitments_handler({
        "commitments": [{"what": "the signed agreement", "owed_by": "the ministry",
                         "due": date(2026, 1, 1)}],
        "today": date(2026, 1, 19)}, {})
    chasers = result["outputs"][1]["drafts"]
    assert len(chasers) == 1
    assert chasers[0]["approval_gated"] is True
    assert "escalate" in chasers[0]["schedule"]


def test_weekly_look_ahead_compiles_all_sections():
    result = weekly_look_ahead_handler({"deadlines": ["funder report Friday"],
                                        "early warnings": ["board pack paper late"]}, {})
    sections = result["outputs"][0]["sections"]
    assert sections["deadlines"] == ["funder report Friday"]
    assert "early warnings" in sections
