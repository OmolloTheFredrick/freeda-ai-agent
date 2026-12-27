"""How a Level 2 card reaches a human: Freeda's approval broker (desktop/phone).

Inside the app process a UI sink is already registered (the workspace window, which
relays to the phone), so the card shows on both. From a standalone demo process there
is no sink, so a relay sink hands the card to the workspace window without changing the
demo code.

Two hardening rules, learned from the Day-3 "delivery race":

- a transient publish failure is **retried**, because the broker treats a sink that
  returns False as "not delivered" and denies the request immediately -- one failed
  write must not silently drop the card;
- the demo **cleans up after itself**: a stale card from a crashed earlier run is
  withdrawn before a new one is raised, and its own card is withdrawn when the wait
  ends, so nothing lingers in the relay store.
"""
from __future__ import annotations

import time
from typing import Any

#: Publish to the relay is retried this many times before giving up (then it denies).
PUBLISH_RETRIES = 3
PUBLISH_BACKOFF = 0.25
#: The relay kind the demo's cards use (see ``policy.AuthorityGate.request``).
DEMO_KIND = "ihsan_demo"


def _relay() -> Any:
    from freeda_app.runtime import approval_relay

    return approval_relay


def _timeout() -> float:
    from freeda_app.runtime import approvals

    return approvals.DEFAULT_TIMEOUT


def _relay_sink(payload: dict[str, Any]) -> bool:
    """Offer the card to the workspace window (which relays to the phone).

    Returns True once it is published. Retries a few times, because the broker
    reads a False sink as a decline and would otherwise drop the card.
    """
    relay = _relay()
    for attempt in range(PUBLISH_RETRIES):
        try:
            if relay.delegate(payload, relay.SURFACE_DESKTOP, _timeout()):
                return True
        except Exception:  # noqa: BLE001 - a broken relay must never approve
            return False
        if attempt < PUBLISH_RETRIES - 1:
            time.sleep(PUBLISH_BACKOFF)
    return False


def stale_cards() -> list[str]:
    """Ids of unanswered demo cards left in the relay store (a crashed earlier run)."""
    relay = _relay()
    try:
        cards = relay.pending_for(relay.SURFACE_DESKTOP)
    except Exception:  # noqa: BLE001 - cleanup must never break a demo run
        return []
    return [str(card.get("id")) for card in cards
            if str(card.get("kind")) == DEMO_KIND and card.get("id")]


def clear_stale_cards() -> int:
    """Withdraw the demo's own unanswered cards; returns how many were cleared."""
    relay = _relay()
    ids = stale_cards()
    for request_id in ids:
        try:
            relay.withdraw(request_id)
        except Exception:  # noqa: BLE001 - cleanup must never break a demo run
            pass
    return len(ids)


def _withdraw(request_id: Any) -> None:
    request_id = str(request_id or "")
    if not request_id:
        return
    try:
        _relay().withdraw(request_id)
    except Exception:  # noqa: BLE001 - cleanup must never break a demo run
        pass


def ask_via_ui(request: Any) -> bool:
    """Raise the approval card and return the CEO's answer.

    Uses a local UI sink when present; otherwise relays to the workspace window.
    Denies safely on timeout, and -- on the relay path -- clears any stale demo card
    first and withdraws its own card when the wait ends, so nothing lingers.
    """
    from freeda_app.runtime import approvals

    used_relay = False
    if not approvals.BROKER.has_sink():
        clear_stale_cards()
        approvals.BROKER.set_sink(_relay_sink)
        used_relay = True
    try:
        decision = approvals.BROKER.request(request, timeout=approvals.DEFAULT_TIMEOUT)
        return bool(decision.approved)
    finally:
        if used_relay:
            _withdraw(getattr(request, "id", ""))
