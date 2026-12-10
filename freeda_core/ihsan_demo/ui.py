"""How a Level 2 card reaches a human: Freeda's approval broker (desktop/phone).

Inside the app process a UI sink is already registered (the workspace window,
which relays to the phone), so the card shows on both. From a standalone demo
process there is no sink, so a relay sink hands the card to the workspace window
without changing the demo code.
"""
from __future__ import annotations

from typing import Any


def _relay_sink(payload: dict[str, Any]) -> bool:
    """Offer the card to the workspace window (which relays to the phone)."""
    import approvals
    import approval_relay

    return approval_relay.delegate(payload, approval_relay.SURFACE_DESKTOP,
                                   approvals.DEFAULT_TIMEOUT)


def ask_via_ui(request: Any) -> bool:
    """Raise the approval card and return the CEO's answer.

    Uses a local UI sink when present; otherwise relays to the workspace window.
    Denies safely on timeout, so a closed window never approves an action.
    """
    import approvals

    if not approvals.BROKER.has_sink():
        approvals.BROKER.set_sink(_relay_sink)
    decision = approvals.BROKER.request(request, timeout=approvals.DEFAULT_TIMEOUT)
    return bool(decision.approved)