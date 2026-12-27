"""End-to-end: a routed artifact cannot escape the skill engine on one approval."""
from __future__ import annotations

from pathlib import Path

import pytest

from freeda_core.ihsan_personas import PrototypeContext
from freeda_core.ihsan_personas.approval_routes import ApprovalRouter
from freeda_core.ihsan_personas.authority import Approval
from freeda_core.ihsan_personas.audit import digest

CONTROLBOOK = Path(__file__).resolve().parents[1] / "docs" / "ihsan" / "controlbook"


@pytest.fixture()
def context(tmp_path):
    return PrototypeContext.build(tmp_path / "state")


def _engine(context, skill_id="ia-deal-intake-screening"):
    activation = context.personas.activate(
        "investment-analyst", mode="work",
        principal_permissions={"deal-register"}, task_grant={"deal-register"})
    return activation


def test_memo_send_blocked_despite_single_approval(context):
    """Even with a valid exact-artifact approval, a memo cannot send: it must
    travel its route first."""
    activation = _engine(context)
    memo = {"title": "fisheries JV", "version": 1}
    approval = Approval(approved=True, approver="ceo", artifact_hash=digest(memo))
    rows = [{
        "action": "send_email",
        "artifact": memo,
        "artifact_kind": "investment-memo",
        "operation": "send_email",
        "arguments": {"draft_id": "d1"},
    }]
    context.plane.save_draft("d1", to="x@example.invalid", subject="s", body="b")
    results, problems = context.engine._external_actions(activation, rows, approval)
    assert problems, "the release gate must refuse"
    assert "must travel" in problems[0]
    assert results[0]["decision"]["allowed"] is False
    # and nothing was sent through the integration plane
    assert not getattr(context.plane, "sent", []) or all(
        m.get("draft_id") != "d1" for m in context.plane.sent)


def test_memo_send_allowed_after_completed_route(context):
    activation = _engine(context)
    memo = {"title": "fisheries JV", "version": 1}
    router = ApprovalRouter.from_controlbook(CONTROLBOOK)
    inst = router.open("investment_memo", memo)
    router.advance_agent_step(inst)
    for approver in ("sharia-panel", "ceo", "adeso-cfo", "ic-chair", "ic-chair"):
        router.approve_step(inst, approver=approver, artifact=memo, token_valid=True)
    router.skip_conditional_step(inst, "within committee limits")
    router.skip_conditional_step(inst, "not a reserved matter")
    rows = [{
        "action": "send_email",
        "artifact": memo,
        "artifact_kind": "investment-memo",
        "route_instance": inst,
        "operation": "send_email",
        "arguments": {"draft_id": "d1"},
    }]
    approval = Approval(approved=True, approver="ceo", artifact_hash=digest(memo))
    context.plane.save_draft("d1", to="committee@example.invalid", subject="memo", body="v1")
    results, problems = context.engine._external_actions(activation, rows, approval)
    # full pipeline: gate passes, authority token matches, the draft is actually sent
    assert not problems, problems
    assert results[0]["decision"]["allowed"] is True
    assert any(m.get("draft_id") == "d1" for m in context.plane.sent)


def test_payment_blocked_until_bank_side_completes(context):
    activation = _engine(context)
    payment = {"invoice": "sup-1", "amount": 100}
    router = ApprovalRouter.from_controlbook(CONTROLBOOK)
    inst = router.open("payments", payment)
    router.advance_agent_step(inst)  # prepare+check
    router.advance_agent_step(inst)  # vetting enforcement
    router.approve_step(inst, approver="ceo", artifact=payment, token_valid=True)
    rows = [{
        "action": "send_email",
        "artifact": payment,
        "artifact_kind": "payment",
        "route_instance": inst,
        "operation": "send_email",
        "arguments": {"draft_id": "pay-1"},
    }]
    approval = Approval(approved=True, approver="ceo", artifact_hash=digest(payment))
    results, problems = context.engine._external_actions(activation, rows, approval)
    assert any("maker_enters_at_bank" in p for p in problems)
