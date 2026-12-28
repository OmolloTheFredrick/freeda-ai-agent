"""The wave-1 remainder: stage gates, originals unedited, vetting outcomes."""
import pytest
from freeda_core.ihsan_personas.workflow_wave1 import (
    HandlerError, capital_raising_handler, deal_files_handler, deal_register_handler,
    deal_structure_handler, partner_tracker_handler, project_plan_handler, vetting_handler,
)


def test_stage_moves_need_a_ceo_decision():
    with pytest.raises(HandlerError, match="only after a CEO decision"):
        deal_register_handler({"deal": {"name": "x"}, "stage move": {"to": "Committee"}}, {})


def test_stage_moves_need_requirements_met():
    with pytest.raises(HandlerError, match="requirements unmet"):
        deal_register_handler({"stage move": {"to": "Committee", "ceo decision": True,
                                              "requirements": [{"what": "sharia review", "met": False}]}}, {})
    ok = deal_register_handler({"stage move": {"to": "Committee", "ceo decision": True,
                                               "requirements": [{"what": "sharia review", "met": True}]}}, {})
    assert ok["outputs"][0]["type"] == "register-update"


def test_missing_terms_are_surfaced():
    result = deal_structure_handler({"terms": {"equity": "60/40"}}, {})
    out = result["outputs"][0]
    assert "valuation" in out["missing_terms"]
    assert "governance" in out["missing_terms"]


def test_off_market_terms_noted():
    result = deal_structure_handler({
        "terms": {"equity": "90/10", "valuation": "$2m", "governance": "x", "distributions": "x",
                  "contributions": "x", "information rights": "x", "transfer": "x", "exit": "x"},
        "standard positions": {"equity": "70/30"}}, {})
    assert result["outputs"][1]["off_market_terms"][0]["term"] == "equity"


def test_partner_originals_never_edited():
    with pytest.raises(HandlerError, match="never edited"):
        deal_files_handler({"documents": [{"is partner original": True, "modified": True,
                                           "standard name": "x"}]}, {})
    ok = deal_files_handler({"documents": [{"is partner original": True, "modified": False}]}, {})
    assert ok["outputs"][0]["documents"][0]["working copy"] is True


def test_unscreened_partner_flagged():
    result = partner_tracker_handler({"partner": {"organisation": "Gulf Capital"}}, {})
    assert result["escalations"][0]["code"] == "unscreened-partner"


def test_capital_raising_stages_fixed_and_pledges_tracked():
    with pytest.raises(HandlerError, match="not a prospect stage"):
        capital_raising_handler({"prospects": [{"stage": "Maybe"}]}, {})
    result = capital_raising_handler({
        "prospects": [{"stage": "Committed"}, {"stage": "Prospect"}],
        "pledges": [{"amount": 100000, "received": 40000}],
        "funder reports": [{"what": "annual", "overdue": True}]}, {})
    out = result["outputs"][0]
    assert out["outstanding"] == 60000
    assert result["escalations"][0]["code"] == "funder-report-overdue"


def test_vetting_outcome_is_cleared_or_stopped():
    stopped = vetting_handler({"entity": "Daryeel", "entity kind": "vendor",
                               "checks passed": ["sanctions"]}, {})
    out = stopped["outputs"][0]
    assert out["outcome"] == "stopped"
    assert "registration" in out["missing_checks"]
    assert any(e["code"] == "vetting-stopped" for e in stopped["escalations"])
    cleared = vetting_handler({
        "entity": "Daryeel", "entity kind": "vendor",
        "checks passed": ["sanctions", "registration", "tax-compliance", "owners",
                          "links-to-board-or-staff"]}, {})
    assert cleared["outputs"][0]["outcome"] == "cleared"


def test_vetting_sharia_concern_referred():
    result = vetting_handler({
        "entity": "x", "entity kind": "vendor", "possible sharia concern": True,
        "checks passed": ["sanctions", "registration", "tax-compliance", "owners",
                          "links-to-board-or-staff"]}, {})
    assert any(e["code"] == "sharia-referral" for e in result["escalations"])


def test_vetting_unknown_category_raises():
    with pytest.raises(HandlerError, match="not a vettable category"):
        vetting_handler({"entity": "x", "entity kind": "friend"}, {})
