"""Approval-route engine for the Ihsan control plane.

The twelve routes in ``authority.json`` (reconciled to the client specification,
decision 0253) are controlled configuration. This module executes them as state
machines: a route instance advances one step at a time, human-approval steps need
an exact-artifact approval token, and route-specific prohibitions are enforced in
code rather than documented. The agent never decides: it prepares, tracks and
chases; people approve.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .audit import digest

# Steps whose names mark them as human decisions the agent can never perform.
# The agent's own steps (drafts/prepares/assembles/checks) are executable by it;
# everything else requires a human approval token bound to the exact artifact.
AGENT_STEP_PREFIXES = (
    "investment_analyst_drafts",
    "agent_drafts",
    "cos_prepares",
    "cos_assembles",
    "cos_reviews",
    "cos_drafts",
    "cos_checks",
    "ea_prepares",
    "ea_finds",
    "ea_sends",
    "agent_prepares",
    "agent_reconciles",
    "papers_started",
    "drafts_to_three_chairs",
    "planning_meeting",
    "lead_persona_drafts",
    # automated checks and pipeline tracking the agent performs itself:
    # enforcement is the agent's job, the decision never is.
    "no_vetting_no_payment",
    "invoice_matched",
    "request",
    "quotes_three",
    "then_payments_route",
)

# Routes where the CEO is prohibited from being the approver: she never approves
# her own trips, expense claims or cash advances (Workflows §5, Build List §15).
CEO_SELF_APPROVAL_BANNED_ROUTES = {"ceo_trips_claims_advances"}

# Conditional steps apply only when their condition holds; the condition values
# are settings/inputs, never hard-coded. A conditional step is encoded with a
# suffix after a colon in the route table, or matched by prefix here.
CONDITIONAL_STEP_PREFIXES = (
    "board_if_above_committee_limits",
    "adeso_kenya_consent_if_reserved_matter",
    "lawyer_review_where_legal",
)


class RouteError(ValueError):
    """A route violation: skipped step, wrong approver or agent overreach."""


@dataclass
class RouteInstance:
    """One artefact moving through one approval route."""

    route: str
    steps: list[str]
    artifact_hash: str
    position: int = 0
    records: list[dict[str, Any]] = field(default_factory=list)
    completed: bool = False

    @property
    def current_step(self) -> str | None:
        if self.completed or self.position >= len(self.steps):
            return None
        return self.steps[self.position]

    def is_agent_step(self, step: str) -> bool:
        return step.startswith(AGENT_STEP_PREFIXES)

    def is_conditional_step(self, step: str) -> bool:
        return step.startswith(CONDITIONAL_STEP_PREFIXES)


def load_routes(controlbook_root) -> dict[str, list[str]]:
    """Read the controlled route table from authority.json."""
    import json
    from pathlib import Path

    data = json.loads((Path(controlbook_root) / "authority.json").read_text(encoding="utf-8"))
    routes = data.get("approval_routes") or {}
    if not isinstance(routes, dict) or not routes:
        raise ValueError("authority.json: approval_routes missing")
    return {name: list(steps) for name, steps in routes.items()}


class ApprovalRouter:
    """Executes the controlled approval routes."""

    def __init__(self, routes: dict[str, list[str]]):
        if not routes:
            raise ValueError("ApprovalRouter needs at least one route")
        self.routes = routes
        # Registered enforcement checks for automated agent steps: the step
        # cannot advance while the check finds blocks. Keyed by step name.
        self.step_checks: dict[str, Any] = {}

    def register_check(self, step: str, check) -> None:
        """Bind an enforcement check to an automated step — for example the
        no-vetting-no-payment check on the payments route's vetting step.
        The callable receives the artifact and returns a list of blocks."""
        self.step_checks[step] = check

    @classmethod
    def from_controlbook(cls, controlbook_root) -> "ApprovalRouter":
        return cls(load_routes(controlbook_root))

    def open(self, route: str, artifact: Any) -> RouteInstance:
        if route not in self.routes:
            raise RouteError(f"unknown route {route}")
        return RouteInstance(route=route, steps=list(self.routes[route]),
                             artifact_hash=digest(artifact))

    def advance_agent_step(self, inst: RouteInstance, artifact: Any = None) -> str:
        """The agent performs its own preparatory step. Human steps are refused.
        Where the step is an automated enforcement check with a registered
        checker, the artifact must pass: a failing check blocks the route —
        that is what 'no vetting, no payment' means in practice."""
        step = inst.current_step
        if step is None:
            raise RouteError("route already complete")
        if not inst.is_agent_step(step):
            raise RouteError(f"step '{step}' is a human decision; the agent cannot perform it")
        check = self.step_checks.get(step)
        if check is not None:
            if artifact is None:
                raise RouteError(f"step '{step}' is an enforcement check; it needs the artifact")
            blocks = list(check(artifact))
            if blocks:
                detail = "; ".join(
                    f"[{getattr(b, 'rule', 'block')}] {getattr(b, 'detail', str(b))}"
                    for b in blocks)
                raise RouteError(f"step '{step}' blocks the route: {detail}")
            if digest(artifact) != inst.artifact_hash:
                raise RouteError("artifact changed since the route opened; the check means nothing")
        inst.records.append({"step": step, "actor": "agent", "at": time.time()})
        inst.position += 1
        self._finish_if_done(inst)
        return step

    def skip_conditional_step(self, inst: RouteInstance, reason: str) -> str:
        """Record that a conditional step does not apply to this artifact."""
        step = inst.current_step
        if step is None:
            raise RouteError("route already complete")
        if not inst.is_conditional_step(step):
            raise RouteError(f"step '{step}' is not conditional; it cannot be skipped")
        if not reason or not reason.strip():
            raise RouteError("a conditional step can only be skipped with a recorded reason")
        inst.records.append({"step": step, "actor": "agent", "skipped": True,
                             "reason": reason, "at": time.time()})
        inst.position += 1
        self._finish_if_done(inst)
        return step

    def approve_step(self, inst: RouteInstance, *, approver: str, artifact: Any,
                     token_valid: bool) -> str:
        """A human approves the current step for the exact artifact.

        ``token_valid`` is the caller's proof that an exact-artifact approval token
        exists (see authority.Approval.valid_for); the engine re-checks the artifact
        hash itself so a stale edit can never ride an old approval.
        """
        step = inst.current_step
        if step is None:
            raise RouteError("route already complete")
        if inst.is_agent_step(step):
            raise RouteError(f"step '{step}' is the agent's own work; it needs no approval")
        if digest(artifact) != inst.artifact_hash:
            raise RouteError("artifact changed since the route opened; approval matches nothing")
        if not token_valid:
            raise RouteError("no valid exact-artifact approval token")
        if inst.route in CEO_SELF_APPROVAL_BANNED_ROUTES and approver == "ceo":
            raise RouteError("the CEO never approves her own trips, claims or advances")
        inst.records.append({"step": step, "actor": approver, "approved": True,
                             "at": time.time()})
        inst.position += 1
        self._finish_if_done(inst)
        return step

    @staticmethod
    def _finish_if_done(inst: RouteInstance) -> None:
        if inst.position >= len(inst.steps):
            inst.completed = True
