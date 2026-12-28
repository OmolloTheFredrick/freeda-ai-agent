"""The CoS core wave-2 batch."""
import pytest

from freeda_core.ihsan_personas.workflow_wave2b import (
    HandlerError, audit_preparation_handler, compliance_policy_sharia_handler,
    contract_drafting_handler, governance_framework_handler, payments_to_approve_handler,
    procurement_handler, related_party_handler,
)


def test_payments_presented_with_blocks_never_released():
    result = payments_to_approve_handler({"payments": [
        {"id": "p1", "payee": "unvetted supplier", "amount": 5000, "kind": "supplier"}]}, {})
    batch = result["outputs"][0]
    assert batch["payments"][0]["blocks"]                    # unvetted: blocked
    assert batch["payments"][0]["ready"] is False
    assert "never" in batch["note"]


def test_procurement_splitting_is_detected_arithmetically():
    result = procurement_handler({
        "purchase": {"amount": 4_000}, "threshold": 10_000, "quotes": [],
        "related purchases same supplier": [{"amount": 7_000}]}, {})
    codes = {f["code"] for f in result["escalations"]}
    assert "splitting-to-duck-threshold" in codes            # 4k + 7k together cross 10k


def test_procurement_insufficient_quotes_flagged():
    result = procurement_handler({"purchase": {"amount": 15_000}, "threshold": 10_000,
                                  "quotes": [{"supplier": "a", "price": 15_000}]}, {})
    assert any(f["code"] == "insufficient-quotes" for f in result["escalations"])


def test_sharia_questions_are_referred_never_answered():
    result = compliance_policy_sharia_handler({"policy": "investment policy",
                                               "sharia questions": ["is this structure compliant?"]}, {})
    referral = result["outputs"][1]["referrals"][0]
    assert referral["to"] == "sharia advisor"
    assert "never answered" in referral["note"]


def test_contracts_draft_only_from_templates():
    with pytest.raises(HandlerError, match="approved templates"):
        contract_drafting_handler({}, {})
    result = contract_drafting_handler({"template": "consultancy-v3", "terms": {}}, {})
    assert result["outputs"][0]["status"].startswith("first draft")


def test_related_party_log_escalates_missing_agreements():
    result = related_party_handler({"transactions": [
        {"parties": "ihsan-adeso", "amount": 20_000, "agreement": "", "date": "2026-12-01"}]}, {})
    assert result["escalations"][0]["code"] == "transfer-without-signed-agreement"
    assert result["record_writes"]                             # and still logged — openly


def test_audit_gaps_disclosed_never_filled():
    result = audit_preparation_handler({"auditor requests": [{"item": "bank mandate"}],
                                        "available evidence": {}}, {})
    pack = result["outputs"][0]
    assert pack["gaps"][0]["item"] == "bank mandate"
    assert "never reconstructed" in pack["gaps"][0]["note"]


def test_unversioned_governance_documents_escalate():
    result = governance_framework_handler({"documents": [{"title": "board charter"}]}, {})
    assert result["escalations"][0]["code"] == "unversioned-governance-document"


def test_handlers_registered(tmp_path):
    from freeda_core.ihsan_personas.runner import PrototypeContext
    ctx = PrototypeContext.build(tmp_path)
    for skill in ("cos.payments-to-approve", "cos.procurement", "cos.compliance-policy-sharia",
                  "cos.contract-drafting", "cos.related-party-log-grants-adeso",
                  "cos.audit-preparation", "cos.governance-framework"):
        assert skill in ctx.engine.handlers
