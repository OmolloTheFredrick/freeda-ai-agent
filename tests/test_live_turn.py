"""The live-turn snapshot is per principal, and a claim is per turn.

The desktop and the phone bridge each keep a snapshot of the live turn so a
reconnecting window can recover it. With one shared file, a Telegram family or
partner turn overwrote the owner's snapshot -- their prompt surfaced briefly in
the owner's window. The snapshot is now keyed by principal, so the owner only
ever reads the owner's file.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace

import surface
from freeda_core import access

import live_turn


def _principal(**kw):
    base = replace(access.OWNER_LOCAL, surface="telegram", auth="telegram")
    return replace(base, **kw)


TASHA = _principal(id="tasha", name="Tasha", role="partner")
BRYAN = _principal(id="bryan", name="Bryan", role="family")
OWNER_TG = _principal(id="owner", name="Fred", role="owner")


def test_owner_and_principal_use_different_files(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    assert live_turn._path(None).name == "live_turn.json"
    assert live_turn._path(access.OWNER_LOCAL).name == "live_turn.json"
    assert live_turn._path(OWNER_TG).name == "live_turn.json"
    assert live_turn._path(TASHA).name == "live_turn.tasha.json"
    assert live_turn._path(BRYAN).name == "live_turn.bryan.json"


def test_two_principals_never_share_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    names = {live_turn._path(p).name for p in (TASHA, BRYAN, OWNER_TG, None)}
    assert names == {"live_turn.json", "live_turn.tasha.json", "live_turn.bryan.json"}


def test_snapshot_is_isolated_per_principal(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    owner_turn = live_turn.begin("owner prompt", "phone", "chat")
    tasha_turn = live_turn.begin("tasha secret", "telegram", "chat", principal=TASHA)

    owner = live_turn.snapshot()
    tasha = live_turn.snapshot(TASHA)

    assert owner["prompt"] == "owner prompt"
    assert tasha["prompt"] == "tasha secret"
    # The owner's snapshot -- what the desktop reads -- never shows Tasha's turn.
    assert "tasha" not in owner["prompt"].lower()
    assert live_turn.owner() == "phone"
    assert live_turn.owner(TASHA) == "telegram"
    # Cleanup keeps the module's turn->path map from leaking across tests.
    live_turn.finish(owner_turn, "complete", reply="ok")
    live_turn.finish(tasha_turn, "complete", reply="ok")


def test_events_and_finish_land_in_the_turns_file(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    turn = live_turn.begin("hi tasha", "telegram", "chat", principal=TASHA)
    live_turn.event(turn, "text", {"text": "hello"})
    live_turn.finish(turn, "complete", reply="hello")

    tasha = live_turn.snapshot(TASHA)
    assert tasha["status"] == "complete"
    assert tasha["reply"] == "hello"
    # Nothing was written to the owner's file for Tasha's turn.
    assert live_turn.snapshot() == {"status": "idle", "events": []}


def test_snapshot_publishes_ordered_blocks(tmp_path, monkeypatch):
    """An adopted turn carries ordered parts, so its fold shows the responses."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    turn = live_turn.begin("do a thing", "workspace", "code")
    live_turn.event(turn, "reasoning", {"text": "first I look"})
    live_turn.event(turn, "text", {"text": "Looking now"})
    # A tool boundary is not a stream event, so it flushes what came before it.
    live_turn.event(turn, "tool_start", {"name": "shell", "args": {"cmd": "ls"}})
    live_turn.event(turn, "tool_end", {"name": "shell", "result": "ok"})
    live_turn.event(turn, "text", {"text": "Now the answer"})
    live_turn.finish(turn, "complete", reply="Now the answer")

    data = live_turn.snapshot()
    assert [b["kind"] for b in data["blocks"]] == ["reasoning", "text", "tool", "text"]
    assert data["blocks"][0]["text"] == "first I look"
    assert data["blocks"][1]["text"] == "Looking now"
    assert data["blocks"][2]["name"] == "shell" and data["blocks"][2]["result"] == "ok"
    assert data["blocks"][3]["text"] == "Now the answer"


def test_streamed_text_rewrites_its_block_in_place(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    turn = live_turn.begin("hi", "workspace", "code")
    live_turn.event(turn, "text", {"text": "Hello"})
    live_turn.event(turn, "text", {"text": "Hello there"})  # cumulative reseed
    live_turn.event(turn, "tool_start", {"name": "x"})       # flush the stream
    live_turn.finish(turn, "complete", reply="Hello there")

    blocks = live_turn.snapshot()["blocks"]
    assert [b["kind"] for b in blocks] == ["text", "tool"]
    assert blocks[0]["text"] == "Hello there"


def test_claim_is_scoped_to_the_principal(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    owner_turn = live_turn.begin("owner prompt", "workspace", "chat")
    tasha_turn = live_turn.begin("tasha prompt", "telegram", "chat", principal=TASHA)

    claimed = live_turn.claim(tasha_turn, "phone", principal=TASHA)

    assert claimed is not None and claimed["owner"] == "phone"
    assert live_turn.snapshot(TASHA)["owner"] == "phone"
    # The owner's own turn is untouched by a claim on Tasha's turn.
    assert live_turn.snapshot()["owner"] == "workspace"
    # A claim with the wrong-turn id is refused.
    assert live_turn.claim(owner_turn, "phone", principal=TASHA) is None
    live_turn.finish(owner_turn, "complete", reply="ok")
    live_turn.finish(tasha_turn, "complete", reply="ok")


def test_concurrent_claims_keep_their_own_face():
    """A turn's face rides the context, so two turns in one process don't mix."""

    async def one(face: str) -> str:
        with surface.claim(face):
            await asyncio.sleep(0.01)  # cross a suspension point
            return surface.active().face

    async def main():
        return await asyncio.gather(one("phone"), one("telegram"))

    assert asyncio.run(main()) == ["phone", "telegram"]


def test_unclaimed_context_falls_back_to_the_process_surface():
    surface.set_surface(surface.Surface("phone"))
    try:
        assert surface.active().face == "phone"
    finally:
        surface.set_surface(None)
    assert surface.active().face == "desktop"
