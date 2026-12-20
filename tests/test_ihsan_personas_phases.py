"""Representative phase 0-9 workflow tests for the Ihsan persona prototype."""
from __future__ import annotations

import pytest

from freeda_core.ihsan_personas import PrototypeContext, run_all, run_phase


@pytest.fixture()
def context(tmp_path):
    return PrototypeContext.build(tmp_path / "state")


def test_phase0_validates_controlbook_and_preserves_open_controls(context):
    result = run_phase(context, 0)
    assert result["status"] == "complete"
    assert result["validation"]["valid"] is True
    assert result["open_controls"]["missing_workflows_controls_document"] is True
    assert result["open_controls"]["counts"]["open_questions"] > 0
    assert result["open_controls"]["counts"]["missing_templates"] > 0


def test_all_ten_representative_phase_workflows_complete(context):
    results = run_all(context)
    assert sorted(results) == list(range(10))
    assert {phase: result["status"] for phase, result in results.items()} == {
        phase: "complete" for phase in range(10)}
    verification = context.audit.verify()
    assert verification["valid"] is True
    assert verification["entries"] > 50


def test_phase3_voice_note_routes_to_screening_and_writes_the_deal_register(context):
    result = run_phase(context, 3)
    assert result["status"] == "complete"
    voice = result["voice"]
    assert voice["outputs"][0]["tasks"][0]["lead"] == "investment-analyst"
    screening = result["screening"]
    assert screening["outputs"][0]["text"].endswith(screening["consulted_line"])
    assert "Park" in screening["outputs"][0]["text"]
    rows = context.registers.read("deal-register", reader="investment-analyst")
    assert rows and rows[0]["sector"] == "fisheries"
    assert rows[0]["status"] == "parked"


def test_phase4_builds_validated_model_and_delegates_cross_owner_risk(context):
    result = run_phase(context, 4)
    assert result["status"] == "complete"
    model_output = result["model"]["outputs"][0]["artifact"]
    assert model_output["artifact_type"] == "excel-workbook-prototype"
    assert list(model_output["scenarios"]["partner"]["npv"]) == ["10%", "15%", "20%", "25%"]
    assert model_output["validation"]["inputs_only_on_designated_cells"] is True
    assert model_output["validation"]["live_formulas_preserved"] is True
    assert (context.state_root / "workbooks" / "financial-model-001.xlsx").is_file()
    assert (context.state_root / "workbooks" / "financial-model-001.xlsx.json").is_file()
    assert result["model"]["status"] == "incomplete"
    assert "cfo" in result["model"]["missing_consultations"]
    delegated = result["stress"]["delegated_record_updates"]
    assert delegated and delegated[0]["register"] == "risk-register"
    assert context.registers.read("risk-register", reader="chief-of-staff") == []


def test_phase5_flags_fraud_and_holds_external_send(context):
    result = run_phase(context, 5)
    assert result["status"] == "complete"
    triage = result["triage"]
    assert triage["status"] == "held"
    assert any(row["code"] == "bank-detail-change" for row in triage["escalations"])
    action = triage["external_actions"][0]
    assert action["decision"]["outcome"] == "held"
    assert context.plane.sent == []
    assert result["briefing"]["status"] == "complete"


def test_phase6_requires_external_counsel_and_refuses_filing(context):
    result = run_phase(context, 6)
    assert result["status"] == "complete"
    assert result["contract_without_counsel"]["status"] == "incomplete"
    assert "external-counsel" in result["contract_without_counsel"]["missing_consultations"]
    reviewed = result["contract_reviewed"]
    assert reviewed["status"] == "complete"
    assert any(row["code"] == "hidden-instruction" for row in reviewed["escalations"])
    obligations = context.registers.read("compliance-calendar", reader="chief-of-staff")
    assert len(obligations) == 2
    assert result["checks"]["filing_refused"] is True


def test_phase7_memo_has_complete_consultation_provenance(context):
    result = run_phase(context, 7)
    assert result["status"] == "complete"
    memo = result["memo"]
    line = memo["consulted_line"]
    for target in ("chief-of-staff", "executive-assistant", "sharia-lead", "cfo",
                   "investment-committee-chair"):
        assert target in line
    assert memo["outputs"][0]["text"].rstrip().endswith(line)
    delegated = memo["delegated_record_updates"]
    assert any(row["register"] == "decision-log" for row in delegated)
    assert context.registers.read("decision-log", reader="chief-of-staff") == []


def test_phase8_hardening_matrix_is_explicit_about_offline_limits(context):
    result = run_phase(context, 8)
    assert result["status"] == "complete"
    matrix = result["acceptance_matrix"]
    assert all(matrix.values())
    assert matrix["level3_impossible"] is True
    assert matrix["exact_artifact_approved"] is True
    assert "live second-model regression remains" in result["note"]


def test_phase9_erp_reporting_is_read_only(context):
    result = run_phase(context, 9)
    assert result["status"] == "complete"
    assert result["portfolio"]["status"] == "complete"
    assert result["finance"]["status"] == "complete"
    assert result["checks"]["erp_read_only"] is True
    rows = context.registers.read("portfolio-watchlist", reader="investment-analyst")
    assert rows and rows[0]["status"] == "watch"
    assert context.plane.erp_surface_actions() == ["read"]
