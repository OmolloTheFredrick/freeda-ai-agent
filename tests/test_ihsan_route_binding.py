"""Routed artifacts cannot escape on a single approval."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.freeda_core.ihsan_personas.approval_routes import ApprovalRouter
from core.freeda_core.ihsan_personas.route_binding import ReleaseGate, route_for_kind

CONTROLBOOK = Path(__file__).resolve().parents[1] / "docs" / "ihsan" / "controlbook"


@pytest.fixture()
def router():
    return ApprovalRouter.from_controlbook(CONTROLBOOK)


@pytest.fixture()
def gate():
    return ReleaseGate()


def test_every_route_has_a_kind(router):
    bound = {route_for_kind(k) for k in (
        "investment-memo", "board-pack", "formal-notice", "board-or-committee-minutes",
        "meeting-request", "ceo-trip-claim-or-advance", "payment", "purchase-order",
        "outgoing-email-or-document", "contract-for-signature", "policy-for-adoption",
        "reserved-matter-consent-request")}
    assert bound == set(router.routes)


def test_unrouted_kind_uses_single_approval(gate):
    ok, _ = gate.check("quick-answer", {"a": 1}, route_instance=None, single_approval_valid=True)
    assert ok
    ok, reason = gate.check("quick-answer", {"a": 1}, route_instance=None, single_approval_valid=False)
    assert not ok and "no valid approval" in reason


def test_memo_refused_without_route(gate):
    ok, reason = gate.check("investment-memo", {"m": 1}, route_instance=None,
                            single_approval_valid=True)
    assert not ok and "must travel" in reason
    # even a valid single approval cannot release a memo — the route is mandatory


def test_memo_refused_mid_route(gate, router):
    inst = router.open("investment_memo", {"m": 1})
    router.advance_agent_step(inst)
    ok, reason = gate.check("investment-memo", {"m": 1}, route_instance=inst,
                            single_approval_valid=False)
    assert not ok and "waiting on" in reason


def test_memo_released_when_route_completes(gate, router):
    inst = router.open("investment_memo", {"m": 1})
    router.advance_agent_step(inst)
    for approver in ("sharia-panel", "ceo", "adeso-cfo", "ic-chair", "ic-chair"):
        router.approve_step(inst, approver=approver, artifact={"m": 1}, token_valid=True)
    router.skip_conditional_step(inst, "within committee limits")
    router.skip_conditional_step(inst, "not a reserved matter")
    assert inst.completed
    ok, _ = gate.check("investment-memo", {"m": 1}, route_instance=inst, single_approval_valid=False)
    assert ok


def test_edited_artifact_fails_closed(gate, router):
    inst = router.open("investment_memo", {"m": 1})
    router.advance_agent_step(inst)
    for approver in ("sharia-panel", "ceo", "adeso-cfo", "ic-chair", "ic-chair"):
        router.approve_step(inst, approver=approver, artifact={"m": 1}, token_valid=True)
    router.skip_conditional_step(inst, "within limits")
    router.skip_conditional_step(inst, "not reserved")
    ok, reason = gate.check("investment-memo", {"m": 2}, route_instance=inst,
                            single_approval_valid=False)
    assert not ok and "changed" in reason


def test_payment_is_not_paid_on_ceo_approval_alone(gate, router):
    inst = router.open("payments", {"invoice": "x"})
    router.advance_agent_step(inst)  # prepares and checks
    router.advance_agent_step(inst)  # vetting enforcement
    router.approve_step(inst, approver="ceo", artifact={"invoice": "x"}, token_valid=True)
    ok, reason = gate.check("payment", {"invoice": "x"}, route_instance=inst,
                            single_approval_valid=True)
    assert not ok and "maker_enters_at_bank" in reason
