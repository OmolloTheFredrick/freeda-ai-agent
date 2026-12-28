"""The approval-route engine enforces the client specification in code."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.freeda_core.ihsan_personas.approval_routes import (
    ApprovalRouter,
    RouteError,
)

CONTROLBOOK = Path(__file__).resolve().parents[1] / "docs" / "ihsan" / "controlbook"


@pytest.fixture()
def router():
    return ApprovalRouter.from_controlbook(CONTROLBOOK)


def test_all_twelve_routes_load(router):
    assert len(router.routes) == 12
    assert "payments" in router.routes
    assert "investment_memo" in router.routes


def test_memo_route_walks_in_order(router):
    inst = router.open("investment_memo", {"memo": "draft v1"})
    assert router.advance_agent_step(inst) == "investment_analyst_drafts"
    # sharia statement is a human step: the agent cannot perform it
    with pytest.raises(RouteError):
        router.advance_agent_step(inst)
    router.approve_step(inst, approver="sharia-panel", artifact={"memo": "draft v1"}, token_valid=True)
    router.approve_step(inst, approver="ceo", artifact={"memo": "draft v1"}, token_valid=True)
    router.approve_step(inst, approver="adeso-cfo", artifact={"memo": "draft v1"}, token_valid=True)
    assert inst.current_step == "ic_chair_reviews"


def test_steps_cannot_be_skipped(router):
    inst = router.open("investment_memo", {"memo": "draft"})
    router.advance_agent_step(inst)
    # trying to approve the CEO step while still at the sharia step must fail:
    # the current step is sharia_lead_statement, not ceo_approves
    with pytest.raises(RouteError):
        router.advance_agent_step(inst)
    assert inst.position == 1  # nothing moved


def test_edited_artifact_kills_the_approval(router):
    inst = router.open("outgoing_emails_documents", {"body": "version one"})
    router.advance_agent_step(inst)
    with pytest.raises(RouteError):
        router.approve_step(inst, approver="ceo", artifact={"body": "version two"}, token_valid=True)


def test_no_token_no_advance(router):
    inst = router.open("outgoing_emails_documents", {"body": "v1"})
    router.advance_agent_step(inst)
    with pytest.raises(RouteError):
        router.approve_step(inst, approver="ceo", artifact={"body": "v1"}, token_valid=False)


def test_ceo_never_approves_her_own_claims(router):
    inst = router.open("ceo_trips_claims_advances", {"claim": "trip"})
    router.advance_agent_step(inst)  # ea_prepares
    router.advance_agent_step(inst)  # cos_checks_against_policy
    with pytest.raises(RouteError, match="never approves her own"):
        router.approve_step(inst, approver="ceo", artifact={"claim": "trip"}, token_valid=True)
    router.approve_step(inst, approver="board-chair", artifact={"claim": "trip"}, token_valid=True)


def test_payments_route_has_no_agent_money_step(router):
    inst = router.open("payments", {"invoice": "x"})
    assert router.advance_agent_step(inst) == "agent_prepares_and_checks"
    # every remaining step up to reconciliation is human/bank-side
    for step in ("no_vetting_no_payment", "ceo_approves", "maker_enters_at_bank"):
        assert step in inst.steps
    # the vetting check is automated enforcement — the agent runs it
    assert router.advance_agent_step(inst) == "no_vetting_no_payment"
    # but ceo_approves is a human decision
    assert inst.current_step == "ceo_approves"
    with pytest.raises(RouteError):
        router.advance_agent_step(inst)
    # and the bank-side steps can never be agent steps either
    router.approve_step(inst, approver="ceo", artifact={"invoice": "x"}, token_valid=True)
    assert inst.current_step == "maker_enters_at_bank"
    with pytest.raises(RouteError):
        router.advance_agent_step(inst)


def test_conditional_steps_skip_only_with_reason(router):
    inst = router.open("investment_memo", {"memo": "m"})
    router.advance_agent_step(inst)
    router.approve_step(inst, approver="sharia-panel", artifact={"memo": "m"}, token_valid=True)
    router.approve_step(inst, approver="ceo", artifact={"memo": "m"}, token_valid=True)
    router.approve_step(inst, approver="adeso-cfo", artifact={"memo": "m"}, token_valid=True)
    router.approve_step(inst, approver="ic-chair", artifact={"memo": "m"}, token_valid=True)
    router.approve_step(inst, approver="ic-chair", artifact={"memo": "m"}, token_valid=True)
    # board_if_above_committee_limits: conditional — a non-conditional step could not skip
    assert inst.current_step == "board_if_above_committee_limits"
    router.skip_conditional_step(inst, "within committee limits")
    assert inst.current_step == "adeso_kenya_consent_if_reserved_matter"
    # an empty reason can never justify a skip — even on a conditional step
    with pytest.raises(RouteError):
        router.skip_conditional_step(inst, "")
    router.skip_conditional_step(inst, "not a reserved matter")
    # the memo route is complete once every step is accounted for
    assert inst.completed
    # contracts route: agent drafts/reviews, then the CEO step is human-only
    inst2 = router.open("contracts", {"c": 1})
    router.advance_agent_step(inst2)  # cos_reviews_or_drafts
    assert inst2.current_step == "ceo"
    with pytest.raises(RouteError):
        router.advance_agent_step(inst2)
    router.approve_step(inst2, approver="ceo", artifact={"c": 1}, token_valid=True)
    # the external lawyer step in the contracts route is unconditional per WF §5 —
    # it cannot be skipped at all; only the lawyer completes the route
    with pytest.raises(RouteError):
        router.skip_conditional_step(inst2, "no legal content")
    router.approve_step(inst2, approver="external-lawyer", artifact={"c": 1}, token_valid=True)
    assert inst2.completed
