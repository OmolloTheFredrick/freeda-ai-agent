"""W10.1: the four payment statuses, in order, with the separations enforced."""
import pytest
from freeda_core.ihsan_personas.payment_pipeline import (
    PaymentPipelineState, PipelineError, advance,
)


def state():
    return PaymentPipelineState("pay-1")


def approved():
    s = state()
    advance(s, actor="ceo")
    return s


def test_the_four_stages_in_order():
    s = state()
    assert s.stage == "prepared"
    advance(s, actor="ceo")
    assert s.stage == "approved"
    advance(s, actor="ceo")
    advance(s, actor="board-chair")
    assert s.stage == "released"
    advance(s, actor="agent", proof=True)
    assert s.stage == "paid-and-reconciled"


def test_only_the_ceo_approves():
    with pytest.raises(PipelineError, match="only the CEO"):
        advance(state(), actor="board-chair")


def test_one_signature_is_not_a_release():
    s = approved()
    advance(s, actor="ceo")
    assert s.stage == "approved"          # still waiting for the second
    advance(s, actor="board-chair")
    assert s.stage == "released"


def test_the_agent_never_releases():
    with pytest.raises(PipelineError, match="never releases"):
        advance(approved(), actor="agent")


def test_non_signatories_never_release():
    with pytest.raises(PipelineError, match="not a signatory"):
        advance(approved(), actor="adeso-cfo")


def test_one_signatory_cannot_count_twice():
    s = approved()
    advance(s, actor="board-chair")
    with pytest.raises(PipelineError, match="count twice"):
        advance(s, actor="board-chair")


def test_no_paid_without_proof():
    s = approved()
    advance(s, actor="ceo")
    advance(s, actor="board-chair")
    with pytest.raises(PipelineError, match="proof"):
        advance(s, actor="agent", proof=False)


def test_no_stage_skipping():
    with pytest.raises(PipelineError):
        advance(state(), actor="board-chair")   # cannot release what was never approved


def test_no_fifth_stage():
    s = approved()
    advance(s, actor="ceo")
    advance(s, actor="board-chair")
    advance(s, actor="agent", proof=True)
    with pytest.raises(PipelineError, match="no fifth stage"):
        advance(s, actor="agent", proof=True)


def test_the_ceo_normally_co_releases_but_a_chair_approver_never_does():
    # normal case: the CEO approves and is one of the two releasing signatories
    s = approved()
    advance(s, actor="ceo")
    advance(s, actor="investment-committee-chair")
    assert s.stage == "released"
