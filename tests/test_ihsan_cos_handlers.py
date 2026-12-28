"""The CoS first batch: cross-checks, evidence discipline, overrun flags."""
from freeda_core.ihsan_personas.workflow_cos import (
    advisor_management_handler, board_pack_handler, group_registers_handler,
    minutes_decision_log_handler,
)


def test_pack_missing_papers_escalate():
    result = board_pack_handler({"papers": [{"paper": "agenda"}]}, {})
    out = result["outputs"][0]
    assert len(out["missing_papers"]) == 8
    assert result["escalations"][0]["code"] == "pack-incomplete"


def test_figure_disagreement_is_reported_never_averaged():
    result = board_pack_handler({
        "papers": [{"paper": k} for k in ("agenda", "CEO report", "group finance report")],
        "key figures": {"CEO report": {"cash": 410000}, "group finance report": {"cash": 385000}}},
        {})
    out = result["outputs"][0]
    assert len(out["figure_disagreements"]) == 1
    assert out["figure_disagreements"][0]["figure"] == "cash"
    assert "never reconciled silently" in out["note"]


def test_decisions_need_reasoning_and_documents():
    result = minutes_decision_log_handler({
        "decisions": [{"what": "budget approved", "reasoning": "within plan",
                       "documents": ["budget paper"]},
                      {"what": "hiring freeze"}]}, {})
    out = result["outputs"][2]
    assert out["incomplete_records"] == ["hiring freeze"]
    assert out["decisions"][0]["complete"] is True


def test_register_updates_cite_evidence_and_feed_renewals():
    result = group_registers_handler({
        "updates": [{"register": "contracts", "what": "office lease", "source": "signed lease scan",
                     "renewal date": "2027-03-01"},
                    {"what": "insurance policy"}]}, {})
    out = result["outputs"][0]
    assert out["unsourced_entries"] == ["insurance policy"]
    assert "2027-03-01" in out["renewal_dates_to_compliance_calendar"]
    assert out["entries"][0]["kind"] == "new-entry"   # append-only


def test_advisor_overruns_and_missing_terms_flag():
    result = advisor_management_handler({
        "matters": [{"advisor": "Kaplan & Stratton", "matter": "articles",
                     "terms of reference": True, "fee estimate": 5000, "fees billed": 7200},
                    {"advisor": "tax consultant", "matter": "filings"}]}, {})
    codes = {e["code"] for e in result["escalations"]}
    assert "fee-overrun" in codes and "no-terms-of-reference" in codes
    assert result["outputs"][1]["total_billed"] == 7200
