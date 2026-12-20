"""Different principals' bridge turns run at the same time, in their own state.

A Telegram family/partner turn must not queue behind the owner's turn, and its
client, lock and live-turn snapshot must belong to that person alone. The bridge
gives the owner the shared client and ``TURN_LOCK``; every other principal gets
its own client and lock.
"""
from __future__ import annotations

import asyncio
import threading
from dataclasses import replace

from freeda_core import access

from freeda_app.runtime import live_turn


def _principal(**kw):
    base = replace(access.OWNER_LOCAL, surface="telegram", auth="telegram")
    return replace(base, **kw)


TASHA = _principal(id="tasha", name="Tasha", role="partner")
BRYAN = _principal(id="bryan", name="Bryan", role="family")


class _BlockingClient:
    """A client whose chat blocks until *both* concurrent turns have arrived."""

    def __init__(self, reply: str, barrier: threading.Barrier) -> None:
        self.reply = reply
        self.barrier = barrier
        self.seen: list = []

    def chat(self, messages, modes=None, on_event=None, principal=None):
        self.seen.append(principal)
        # Serialised turns deadlock here and break the barrier -> the test fails.
        self.barrier.wait(timeout=10)
        if on_event:
            on_event("text", {"text": self.reply})
        return {"choices": [{"message": {"content": self.reply}}],
                "route": "chat", "provider": "fake", "model": "fake-1"}


def test_principals_run_concurrently_and_stay_isolated(freeda_home, tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    from freeda_app.bridges import mobile_bridge as mb

    barrier = threading.Barrier(2, timeout=10)
    clients = {
        "tasha": _BlockingClient("hello tasha", barrier),
        "bryan": _BlockingClient("hello bryan", barrier),
    }
    monkeypatch.setattr(
        mb, "_client_for",
        lambda principal: clients[access.principal_key(principal)])

    async def main():
        return await asyncio.gather(
            mb.run_turn("how are you?", "chat", source="telegram", principal=TASHA),
            mb.run_turn("how are you?", "chat", source="telegram", principal=BRYAN),
        )

    results = asyncio.run(main())

    assert [r["reply"] for r in results] == ["hello tasha", "hello bryan"]
    # Each turn ran on its own client, with its own principal handed to it.
    assert clients["tasha"].seen[0].id == "tasha"
    assert clients["bryan"].seen[0].id == "bryan"
    # Each turn wrote its own snapshot; neither wrote the owner's file.
    assert live_turn.snapshot(TASHA)["reply"] == "hello tasha"
    assert live_turn.snapshot(BRYAN)["reply"] == "hello bryan"
    assert live_turn.snapshot() == {"status": "idle", "events": []}
    for principal in (TASHA, BRYAN):
        live_turn.finish(live_turn.snapshot(principal)["id"], "complete")


def test_owner_keeps_the_shared_lock_and_client(freeda_home):
    from freeda_app.bridges import mobile_bridge as mb

    assert mb._turn_lock(None) is mb.TURN_LOCK
    assert mb._turn_lock(access.OWNER_LOCAL) is mb.TURN_LOCK
    assert mb._turn_lock(TASHA) is not mb.TURN_LOCK
    assert mb._turn_lock(TASHA) is mb._turn_lock(TASHA)
    assert mb._turn_lock(TASHA) is not mb._turn_lock(BRYAN)
    assert mb._client_for(None) is mb.client


def test_card_routes_to_the_principals_own_chat(freeda_home, monkeypatch):
    from freeda_app.bridges import telegram_bridge as tb

    monkeypatch.setattr(tb, "_LAST_CHAT", "999")
    monkeypatch.setattr(tb, "_CHAT_BY_PRINCIPAL", {"tasha": "111", "bryan": "222"})
    assert tb._card_chat(TASHA) == "111"
    assert tb._card_chat(BRYAN) == "222"
    # No principal (the owner's default path) and an unknown person fall back.
    assert tb._card_chat(None) == "999"
    assert tb._card_chat(_principal(id="stranger", role="friend")) == "999"
