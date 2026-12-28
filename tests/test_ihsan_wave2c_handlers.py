"""The final wave-2 batch — smoke tests for the disciplines, not just the shapes."""
from freeda_core.ihsan_personas.workflow_wave2c import (
    cover_away_handler, document_editing_handler, impact_handler, meeting_follow_up_handler,
    quick_answers_handler, valuation_review_handler, watch_list_handler,
)


def test_follow_up_actions_need_owner_and_date():
    result = meeting_follow_up_handler({"actions": [{"what": "send the paper", "owner": "", "due": ""}]}, {})
    assert result["escalations"][0]["code"] == "action-without-owner-or-date"


def test_quick_answers_are_honest_about_gaps():
    result = quick_answers_handler({"query": "the minister's chief of staff", "records": {}}, {})
    answer = result["outputs"][0]
    assert answer["found"] is False and answer["answer"] is None


def test_editing_changes_exactly_what_is_targeted():
    document = "The fee is 5000 dollars. Payment within 30 days. Signed in Nairobi."
    result = document_editing_handler({"document": document, "corrections": [
        {"old": "5000", "new": "5,000"}]}, {})
    edited = result["outputs"][0]["text"]
    assert "5,000" in edited
    assert edited.replace("5,000", "5000") == document          # nothing else moved


def test_editing_misses_are_flagged_not_improvised():
    result = document_editing_handler({"document": "text", "corrections": [
        {"old": "absent phrase", "new": "replacement"}]}, {})
    assert result["outputs"][0]["missed"][0]["note"].startswith("target text not found")


def test_impact_claims_need_evidence():
    result = impact_handler({"claims": [
        {"what": "200 jobs", "source": "payroll records", "measured": True},
        {"what": "transformed the region"}]}, {})
    out = result["outputs"][0]
    assert len(out["evidenced"]) == 1 and len(out["unevidenced"]) == 1
    assert "never reach a donor document" in out["note"]


def test_watch_list_without_plan_is_the_headline():
    result = watch_list_handler({"deals": [{"name": "fisheries JV", "recovery plan": {}}]}, {})
    assert result["escalations"][0]["code"] == "watch-list-deal-without-recovery-plan"


def test_plan_vs_actual_carries_both_numbers():
    result = valuation_review_handler({"review": {"metrics": [
        {"name": "revenue year 1", "plan": 500_000, "actual": 380_000}]}}, {})
    row = result["outputs"][0]["plan_vs_actual"][0]
    assert row["plan"] == 500_000 and row["actual"] == 380_000
    assert row["variance_pct"] == -24.0


def test_cover_plan_escalates_unassigned_urgent_items():
    result = cover_away_handler({"away period": {"from": "x", "to": "y"},
                                 "open items": [{"what": "board call", "can wait": False}]}, {})
    assert result["escalations"][0]["code"] == "uncovered-items-during-absence"


def test_all_sixteen_registered(tmp_path):
    from freeda_core.ihsan_personas.runner import PrototypeContext
    ctx = PrototypeContext.build(tmp_path)
    expected = ("ea.board-meeting-logistics", "ea.meeting-follow-up", "ea.records-quick-answers",
                "ea.document-production-editing", "ea.invitations-events", "ea.cover-away-gifts",
                "ia.impact", "ia.valuation-exit-post-investment-review", "ia.watch-list-recovery-plans",
                "cos.board-portal-reading-tracker", "cos.endowment-partner-reporting", "cos.people-hr",
                "cos.policy-library", "cos.sop-library", "cos.portfolio-report-business-manager-follow-up",
                "cos.restructure-tracker")
    for skill in expected:
        assert skill in ctx.engine.handlers, skill
