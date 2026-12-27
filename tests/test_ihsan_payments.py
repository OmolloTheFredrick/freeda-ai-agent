"""Payments and vetting: no-vetting-no-payment, invoice matching, fraud flags,
and the structural signatory rules."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.payments import (
    PaymentRequest, ReleasePlan, VettingRecord, check_payment, validate_release,
)

TODAY = date(2026, 1, 15)


def vetted(**kw):
    kw.setdefault("checks_passed", ("sanctions", "registration", "tax-compliance",
                                    "owners", "links-to-board-or-staff"))
    kw.setdefault("cleared_on", TODAY - timedelta(days=30))
    return VettingRecord(entity="acme-water", kind="vendor", **kw)


def payment(**kw):
    kw.setdefault("vetting", vetted())
    kw.setdefault("on_approved_supplier_list", True)
    return PaymentRequest(payment_id="p1", payee="acme-water", payee_kind="vendor",
                          amount=1200.0, currency="USD", **kw)


def test_clean_payment_passes():
    assert check_payment(payment(), TODAY) == []


def test_no_vetting_no_payment():
    blocks = check_payment(payment(vetting=None), TODAY)
    assert [b.rule for b in blocks] == ["no-vetting-no-payment"]


def test_expired_vetting_blocks():
    old = vetted(cleared_on=TODAY - timedelta(days=400))
    blocks = check_payment(payment(vetting=old), TODAY)
    assert "expired" in blocks[0].detail


def test_missing_check_blocks():
    partial = vetted(checks_passed=("sanctions",))
    blocks = check_payment(payment(vetting=partial), TODAY)
    assert "missing checks" in blocks[0].detail
    assert "owners" in blocks[0].detail


def test_owner_or_bank_change_invalidates_immediately():
    record = vetted()
    record.invalidate("bank account changed")
    blocks = check_payment(payment(vetting=record), TODAY)
    assert "invalidated" in blocks[0].detail


def test_supplier_not_on_approved_list_cannot_be_paid():
    blocks = check_payment(payment(on_approved_supplier_list=False), TODAY)
    assert any(b.rule == "approved-supplier-list" for b in blocks)


def test_invoice_must_match_order_and_delivery():
    blocks = check_payment(payment(order_exists=True, invoice_matches_order=True,
                                   invoice_matches_delivery=False), TODAY)
    assert any(b.rule == "invoice-matching" for b in blocks)
    # fully matched: no block
    assert not any(b.rule == "invoice-matching"
                   for b in check_payment(payment(order_exists=True, invoice_matches_order=True,
                                                  invoice_matches_delivery=True), TODAY))


def test_bank_detail_change_is_possible_fraud_until_phone_confirmed():
    blocks = check_payment(payment(bank_details_changed_recently=True), TODAY)
    assert any(b.rule == "possible-fraud" for b in blocks)
    assert "already on file" in blocks[-1].detail
    confirmed = check_payment(payment(bank_details_changed_recently=True,
                                      bank_details_confirmed_by_phone=True), TODAY)
    assert not any(b.rule == "possible-fraud" for b in confirmed)


# -- the signatory rules -----------------------------------------------------

def test_normal_case_ceo_approves_and_co_releases():
    plan = ReleasePlan(approver="ceo", signatories=("ceo", "board-chair"))
    assert validate_release(plan) == []


def test_ceo_away_chair_approves_committee_chair_signs():
    plan = ReleasePlan(approver="board-chair",
                       signatories=("ceo", "investment-committee-chair"))
    assert validate_release(plan) == []


def test_approving_chair_never_releases():
    plan = ReleasePlan(approver="board-chair",
                       signatories=("board-chair", "investment-committee-chair"))
    assert any("never releases" in v for v in validate_release(plan))


def test_exactly_two_signatories():
    assert validate_release(ReleasePlan("ceo", ("ceo",))) != []
    assert validate_release(ReleasePlan("ceo", ("ceo", "board-chair",
                                                "investment-committee-chair"))) != []


def test_adeso_cfo_is_never_a_signatory():
    plan = ReleasePlan(approver="ceo", signatories=("ceo", "adeso-cfo"))
    violations = validate_release(plan)
    assert any("not one of the three" in v for v in violations)


def test_no_one_else_approves():
    plan = ReleasePlan(approver="investment-committee-chair",
                       signatories=("ceo", "board-chair"))
    assert any("only the CEO" in v for v in validate_release(plan))


# -- the vetting check inside the approval route ------------------------------

def test_vetting_check_blocks_the_payments_route():
    from freeda_core.ihsan_personas.approval_routes import ApprovalRouter, RouteError
    import pytest

    router = ApprovalRouter({"payments": ["no_vetting_no_payment", "ceo_approval"]})
    vetting_step = "no_vetting_no_payment"  # the controlled step name from authority.json
    router.register_check(vetting_step, lambda artifact: check_payment(artifact, TODAY))
    bad = payment(vetting=None)
    inst = router.open("payments", bad)
    with pytest.raises(RouteError, match="no-vetting-no-payment"):
        router.advance_agent_step(inst, artifact=bad)
    # a clean payment passes the step
    good = payment()
    inst2 = router.open("payments", good)
    assert router.advance_agent_step(inst2, artifact=good) == vetting_step


def test_enforcement_step_refuses_to_run_blind():
    from freeda_core.ihsan_personas.approval_routes import ApprovalRouter, RouteError
    import pytest

    router = ApprovalRouter({"payments": ["no_vetting_no_payment", "ceo_approval"]})
    router.register_check("no_vetting_no_payment", lambda artifact: check_payment(artifact, TODAY))
    inst = router.open("payments", payment())
    with pytest.raises(RouteError, match="needs the artifact"):
        router.advance_agent_step(inst)
