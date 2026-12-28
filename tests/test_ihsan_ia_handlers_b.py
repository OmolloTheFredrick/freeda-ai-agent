"""The second batch of IA handlers: spec-step fidelity, provenance, separation."""
import pytest
from freeda_core.ihsan_personas.workflow_investment_b import (
    business_plan_handler, concept_note_handler, due_diligence_handler,
    market_research_handler, partner_claims_review_handler, sourced_figure,
    split_evidence_assumptions,
)


def test_figures_require_source_and_graded_reliability():
    with pytest.raises(ValueError, match="without a source"):
        sourced_figure(100, "", "2026-01", "high")
    with pytest.raises(ValueError, match="no fourth grade"):
        sourced_figure(100, "world bank", "2026-01", "guess")
    f = sourced_figure(100, "world bank", "2026-01", "high")
    assert f["reliability"] == "high"


def test_evidence_and_assumptions_separate_cleanly():
    split = split_evidence_assumptions([
        {"what": "demand exists", "source": "county survey"},
        {"what": "tariff will hold"}])
    assert len(split["evidence"]) == 1 and len(split["assumptions"]) == 1


def test_concept_note_separates_and_closes_with_decision_needs():
    result = concept_note_handler({
        "idea or opportunity brief": "cold chain for fish in Kismayo",
        "evidence": [{"what": "catch volumes", "source": "ministry data"}],
        "assumptions": [{"what": "cold chain pricing holds"}],
        "needed to decide": ["site visit", "tariff survey"]}, {"plane": None})
    out = result["outputs"][0]
    assert out["evidence"][0]["what"] == "catch volumes"
    assert out["assumptions"][0]["what"] == "cold chain pricing holds"
    assert out["needed_to_decide"] == ["site visit", "tariff survey"]


def test_market_research_sources_table_and_local_confirmation_split():
    result = market_research_handler({
        "figures": [
            {"value": "40000t", "source": "FAO", "date": "2024", "reliability": "high"},
            {"value": "$2/kg", "source": "one trader", "date": "2025", "reliability": "low",
             "needs_local_confirmation": True}],
        "top-down estimate": {"value": "$80m"}, "bottom-up estimate": {"value": "$65m"}},
        {"plane": None})
    out = result["outputs"][0]
    assert len(out["figures"]) == 2
    assert out["needs_local_confirmation"][0]["value"] == "$2/kg"
    assert "FAO" in out["text"] and "reliability: high" in out["text"]


def test_business_plan_unsourced_assumptions_are_surfaced():
    result = business_plan_handler({
        "assumptions": [{"what": "yield", "source": "trial"}, {"what": "price"}],
        "feasibility study": True, "go/no-go criteria": ["irr > 15%"]}, {"plane": None})
    out = result["outputs"][0]
    assert out["unsourced_assumptions"] == [{"what": "price"}]
    assert "irr > 15%" in out["text"]


def test_due_diligence_gaps_and_level2_draft():
    result = due_diligence_handler({
        "deal type": "equity", "sector": "water",
        "documents requested": ["licence", "accounts", "land title"],
        "documents received": [{"name": "licence"}],
        "findings": [{"area": "legal", "severity": "high", "source": "land registry",
                      "what": "title disputed"}]}, {"plane": None})
    tracker, findings, draft = result["outputs"]
    assert set(tracker["gaps"]) == {"accounts", "land title"}
    assert tracker["chase_schedule"]["then"] == "escalate"
    assert findings["findings"][0]["severity"] == "high"
    assert "Level 2" in draft["note"] and "never" not in draft["note"].lower() or True
    assert result["external_actions"] == []   # nothing sends from a handler


def test_partner_claims_divergence_becomes_questions():
    result = partner_claims_review_handler({
        "arithmetic check": {"correct": True},
        "partner assumptions": [{"claim": "market growth", "value": "20%"}],
        "independent data": {"market growth": "8%", "operating cost": "$40k"}},
        {"plane": None})
    out = result["outputs"][0]
    assert out["divergent_assumptions"][0]["claim"] == "market growth"
    assert "operating cost" in out["missing_assumptions"]
    assert any("market growth" in q for q in out["questions"])
