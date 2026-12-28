"""Binding between produced artifacts and their approval routes.

Some artifacts cannot be released on a single approval: an investment memo must
walk its whole route (sharia, CEO, Adeso CFO, committee chair, committee) before
it reaches the committee; a payment is not paid when the CEO approves — it is
paid after the maker and two signatories act at the bank. This module is the
gate: a routed artifact may leave the building only when its route instance is
complete for the exact artifact hash. Unrouted artifacts keep the single exact-
artifact approval path in ``authority.py``.
"""
from __future__ import annotations

from typing import Any

from .audit import digest
from .approval_routes import RouteInstance

# Which artifact kinds travel which controlled route. The kinds are the skill
# engine's output types; the routes live in authority.json (controlled config).
ARTIFACT_ROUTES = {
    "investment-memo": "investment_memo",
    "board-pack": "board_pack",
    "formal-notice": "formal_notice",
    "board-or-committee-minutes": "minutes",
    "meeting-request": "meeting_requests",
    "ceo-trip-claim-or-advance": "ceo_trips_claims_advances",
    "payment": "payments",
    "purchase-order": "purchases",
    "outgoing-email-or-document": "outgoing_emails_documents",
    "contract-for-signature": "contracts",
    "policy-for-adoption": "policies",
    "reserved-matter-consent-request": "reserved_matters",
}


def route_for_kind(kind: str) -> str | None:
    return ARTIFACT_ROUTES.get(kind)


class ReleaseGate:
    """Decides whether an artifact may have its external effect."""

    def check(self, kind: str, artifact: Any, *,
              route_instance: RouteInstance | None,
              single_approval_valid: bool) -> tuple[bool, str]:
        """Return (allowed, reason). Fails closed: a routed artifact with no route
        instance is refused, and an unrouted artifact still needs its exact-artifact
        approval. A completed route for a *different* version of the artifact is
        not completion at all."""
        route = route_for_kind(kind)
        if route is None:
            if single_approval_valid:
                return True, "exact-artifact approval"
            return False, "no valid approval for this exact artifact"
        if route_instance is None:
            return False, f"'{kind}' must travel the '{route}' route; no route is open"
        if route_instance.route != route:
            return False, f"wrong route open: '{route_instance.route}' instead of '{route}'"
        if route_instance.artifact_hash != digest(artifact):
            return False, "the artifact changed after its route opened; the route matches nothing"
        if not route_instance.completed:
            step = route_instance.current_step
            return False, f"route incomplete; waiting on '{step}'"
        return True, f"route '{route}' complete"
