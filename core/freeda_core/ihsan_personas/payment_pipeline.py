"""The payment pipeline status chain — W10.1.

Workflows §5/§6: exactly four statuses in order —

    Prepared (the agent) → Approved (the CEO in-app, under the delegation of
    authority) → Released (the signatories at the bank) → Paid and reconciled
    (the agent, after proof)

The separation is the control: the agent prepares, the CEO approves, people
release at the bank with personal tokens, and only then does the agent mark
it paid. Nothing may skip a stage, move backwards, or be marked paid before
release. The agent never releases — that stage names human signatories, and
the pipeline refuses to advance through it without two of them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PIPELINE_STAGES = ("prepared", "approved", "released", "paid-and-reconciled")
SIGNATORY_IDS = frozenset({"ceo", "investment-committee-chair", "board-chair"})


class PipelineError(ValueError):
    pass


@dataclass
class PaymentPipelineState:
    payment_id: str
    stage: str = "prepared"
    approved_by: str | None = None
    released_by: list[str] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)

    def validate(self) -> None:
        if self.stage not in PIPELINE_STAGES:
            raise PipelineError(f"'{self.stage}' is not a pipeline stage — the four are fixed")


def advance(state: PaymentPipelineState, *, actor: str, proof: bool = False) -> PaymentPipelineState:
    """Move one stage forward — never more, never backwards, never skipping.

    - prepared → approved: only the CEO approves, in-app, under the delegation
      of authority (the approval itself is the route engine's work; here the
      pipeline records it)
    - approved → released: exactly two of the three signatories act at the
      bank; the agent is not a signatory and can never be one
    - released → paid-and-reconciled: the agent marks it paid only with proof
      of payment in hand
    """
    state.validate()
    index = PIPELINE_STAGES.index(state.stage)
    if index == len(PIPELINE_STAGES) - 1:
        raise PipelineError("the pipeline is complete — there is no fifth stage")
    target = PIPELINE_STAGES[index + 1]

    if target == "approved":
        if actor != "ceo":
            raise PipelineError("only the CEO approves payments in-app, under the delegation of authority")
        state.approved_by = actor
    elif target == "released":
        if actor == "agent":
            raise PipelineError("the agent never releases — release happens at the bank, by people")
        if actor not in SIGNATORY_IDS:
            raise PipelineError(f"'{actor}' is not a signatory — only the CEO and the two chairs are")
        if actor in state.released_by:
            raise PipelineError("one signatory cannot count twice")
        state.released_by.append(actor)
        if len(state.released_by) < 2:
            state.history.append({"event": "first-signature", "actor": actor})
            return state  # one signature is not a release
        if state.approved_by in state.released_by and state.approved_by != "ceo":
            raise PipelineError("the approving chair never releases the same payment")
    elif target == "paid-and-reconciled":
        if not proof:
            raise PipelineError("marked paid only with proof of payment in hand")

    state.stage = target
    state.history.append({"event": f"advanced-to-{target}", "actor": actor})
    return state
