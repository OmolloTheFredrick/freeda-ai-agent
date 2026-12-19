"""The live-turn snapshot is per principal, and a claim is per turn.

The desktop and the phone bridge each keep a snapshot of the live turn so a
reconnecting window can recover it. With one shared file, a Telegram family or
partner turn overwrote the owner's snapshot -- their prompt surfaced briefly in
the owner's window. The snapshot is now keyed by principal, so the owner only
ever reads the owner's file.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from dataclasses import replace

import pytest

from freeda_app.shared import surface
from freeda_core import access

from freeda_app.runtime import live_turn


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


def test_step_count_counts_the_answer_and_skips_tools_and_empty_blocks(tmp_path, monkeypatch):
    """The canonical step count is the journal fold (decision 0146).

    Every non-tool block is a step; the final answer text counts even though a
    surface renders it in the response bubble; empty reasoning/text/narration do
    not count. Both the desktop and the phone read this one number.
    """
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    turn = live_turn.begin("do a thing", "workspace", "code")
    live_turn.event(turn, "reasoning", {"text": "first I look"})
    live_turn.event(turn, "text", {"text": "Looking now"})
    live_turn.event(turn, "tool_start", {"name": "shell", "args": {}})
    live_turn.event(turn, "tool_end", {"name": "shell", "result": "ok"})
    live_turn.event(turn, "route", {"label": "OpenCode · code mode"})
    live_turn.event(turn, "notice", {"detail": "Started a fresh session"})
    live_turn.event(turn, "text", {"text": "The answer"})
    live_turn.finish(turn, "complete", reply="The answer")

    snap = live_turn.snapshot()
    # reasoning + narration + route + notice + answer text; the tool is excluded.
    assert snap["step_count"] == 5
    assert snap["step_count"] == live_turn.fold_step_count(snap["blocks"])

    # Empty content blocks never count; non-content blocks always do.
    assert live_turn.fold_step_count([
        {"kind": "tool", "name": "shell"},
        {"kind": "reasoning", "text": "   "},
        {"kind": "text", "text": ""},
        {"kind": "notice", "text": ""},
    ]) == 1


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


def test_session_snapshot_marks_the_latest_text_part_as_stream(tmp_path, monkeypatch):
    """`text` joins every part; `stream` is the latest narration part.

    A surface drew `text` into one bubble and appended every earlier part. The
    latest text block is the narration on screen, so it is replaced in place --
    and it must survive a tool or thought that follows it, or the bubble flashes
    and vanishes.
    """
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("go", "workspace", "code", session="conv-s")
    live_turn.event(turn, "text", {"text": "first narration"})
    live_turn.event(turn, "tool_start", {"name": "shell"})
    live_turn.event(turn, "tool_end", {"name": "shell", "result": "ok"})
    live_turn.event(turn, "text", {"text": "second narration"})
    # A state event flushes the buffered text without opening a block, so the
    # current part is what the snapshot folds.
    live_turn.event(turn, "state", {"name": "responding"})

    snap = live_turn.snapshot(session="conv-s")
    # `text` is every part joined -- what used to fill one growing bubble.
    assert "first narration" in snap["text"] and "second narration" in snap["text"]
    # `stream` is the latest narration part.
    assert snap["stream"] == "second narration"

    # A tool that follows does not blank the narration: it stays until the next
    # text part replaces it.
    live_turn.event(turn, "tool_start", {"name": "shell"})
    assert live_turn.snapshot(session="conv-s")["stream"] == "second narration"

    # The next part replaces it in place.
    live_turn.event(turn, "text", {"text": "third narration"})
    live_turn.event(turn, "state", {"name": "responding"})
    assert live_turn.snapshot(session="conv-s")["stream"] == "third narration"


def test_two_sessions_keep_their_own_turns(tmp_path, monkeypatch):
    """A second session no longer overwrites the first: each keeps a journal."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    first = live_turn.begin("prompt A", "workspace", "code", session="conv-a")
    second = live_turn.begin("prompt B", "phone", "code", session="conv-b")
    live_turn.event(first, "text", {"text": "answer A"})
    live_turn.finish(first, "complete", reply="answer A")
    live_turn.event(second, "text", {"text": "answer B"})
    live_turn.finish(second, "complete", reply="answer B")

    snap_a = live_turn.snapshot(session="conv-a")
    snap_b = live_turn.snapshot(session="conv-b")
    assert snap_a["session"] == "conv-a"
    assert snap_a["prompt"] == "prompt A" and snap_a["reply"] == "answer A"
    assert snap_b["prompt"] == "prompt B" and snap_b["reply"] == "answer B"
    assert {row["session"] for row in live_turn.sessions()} == {"conv-a", "conv-b"}


def test_since_returns_only_newer_records(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("p", "workspace", "code", session="conv")
    live_turn.event(turn, "tool_start", {"name": "shell"})  # forces a flush
    seen = live_turn.since(session="conv")
    assert seen[0]["type"] == "turn" and seen[-1]["type"] == "tool_start"
    mark = seen[-1]["seq"]

    live_turn.event(turn, "tool_end", {"name": "shell", "result": "ok"})
    live_turn.finish(turn, "complete", reply="done")

    newer = live_turn.since(session="conv", seq=mark)
    assert [row["type"] for row in newer] == ["tool_end", "finish"]
    assert all(row["seq"] > mark for row in newer)


def test_legacy_snapshot_still_answers_a_session_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("hi there", "workspace", "code", session="conv")
    live_turn.event(turn, "tool_start", {"name": "shell"})

    legacy = live_turn.snapshot()  # no session: the compatibility document
    assert legacy["prompt"] == "hi there"
    assert legacy["session"] == "conv"
    assert any(e["type"] == "tool_start" for e in legacy["events"])


def test_claim_still_works_for_a_session_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("p", "workspace", "code", session="conv")
    claimed = live_turn.claim(turn, "phone")
    assert claimed is not None and claimed["owner"] == "phone"
    assert live_turn.snapshot()["owner"] == "phone"


def test_claim_reads_the_named_session(tmp_path, monkeypatch):
    """A turn that is not the newest across sessions can still be taken over.

    The per-principal document only holds the latest ``begin``; without the
    session a claim of an older, still-active turn reads "already finished".
    """
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    old = live_turn.begin("old", "workspace", "code", session="conv-a")
    new = live_turn.begin("new", "workspace", "code", session="conv-b")
    # `conv-b` is newest, so the legacy document no longer holds `old`.
    assert live_turn.claim(old, "phone") is None
    # Naming the session wakes the journal instead of the legacy document.
    claimed = live_turn.claim(old, "phone", session="conv-a")
    assert claimed is not None and claimed["id"] == old
    assert claimed["owner"] == "phone"
    assert live_turn.snapshot(None, "conv-a")["owner"] == "phone"
    assert live_turn.snapshot(None, "conv-b")["owner"] == "workspace"
    live_turn.finish(old, "complete", reply="ok")
    live_turn.finish(new, "complete", reply="ok")


def test_elsewhere_reports_a_turn_in_another_session(tmp_path, monkeypatch):
    """A reader idle in one chat sees the newest turn running in another."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    live_turn.begin("a", "workspace", "code", session="conv-a")
    other = live_turn.begin("b", "phone", "code", session="conv-b")
    # The newest turn is in conv-b, so for a reader in conv-a it is elsewhere.
    seen = live_turn.elsewhere(None, "conv-a")
    assert seen["id"] == other and seen["session"] == "conv-b"
    # For a reader in conv-b it is its own turn, never elsewhere.
    assert live_turn.elsewhere(None, "conv-b")["status"] == "idle"
    # Once it finishes, nothing is running elsewhere.
    live_turn.finish(other, "complete", reply="ok")
    assert live_turn.elsewhere(None, "conv-a")["status"] == "idle"


def test_elsewhere_ignores_a_session_less_turn(tmp_path, monkeypatch):
    """A legacy (session-less) turn is not some other chat's to badge."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    live_turn.begin("legacy", "workspace", "chat")
    assert live_turn.elsewhere(None, "conv-a")["status"] == "idle"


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


def test_workspace_publisher_journals_a_watched_session(tmp_path, monkeypatch):
    """A watched native OpenCode session is mirrored into the session journal.

    The desktop's code window tails a native OpenCode session it is not driving.
    Those turns must reach the phone, so workspace.WorkspaceApi._live_publish
    folds each stream event into live_turn for the session's conversation.
    """
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    # No conversation claims the native session, so the journal is keyed by the
    # native session id (what a phone would ask for).
    from freeda_app.runtime import code_backend
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(code_backend, "conversation_for",
                        lambda backend, session_id: "")

    api = workspace.WorkspaceApi()
    sid = "ses-native-1"
    api._live_publish(sid, "session.execution.started", {"sessionID": sid})
    api._live_publish(sid, "session.reasoning.delta", {"sessionID": sid, "delta": "checking"})
    api._live_publish(sid, "session.text.delta", {"sessionID": sid, "delta": "on it"})
    api._live_publish(sid, "session.tool.input.started",
                      {"sessionID": sid, "id": "t1", "name": "shell"})
    api._live_publish(sid, "session.tool.called",
                      {"sessionID": sid, "id": "t1", "input": {"command": "ls"}})
    api._live_publish(sid, "session.tool.success",
                      {"sessionID": sid, "id": "t1", "content": [{"text": "ok"}]})
    api._live_publish(sid, "session.idle", {"sessionID": sid})

    snap = live_turn.snapshot(session=sid)
    assert snap["status"] == "complete"
    assert snap["session"] == sid
    assert [b["kind"] for b in snap["blocks"]] == ["reasoning", "text", "tool"]
    assert snap["blocks"][1]["text"] == "on it"
    assert snap["blocks"][2]["name"] == "shell" and snap["blocks"][2]["result"] == "ok"

    journal = live_turn.since(session=sid)
    assert journal[0]["type"] == "turn"
    assert journal[-1]["type"] == "finish"
    assert {row["type"] for row in journal} >= {"turn", "reasoning", "text",
                                                "tool_start", "tool_end", "finish"}
    # The compatibility document (no session) also carries the turn.
    assert live_turn.snapshot()["session"] == sid


# -- desktop view scoping (Phase 3.2) ---------------------------------------
#
# The desktop reads the live turn for the conversation *it* is showing. Without
# a session it read the legacy per-principal document and could adopt a turn
# running in another chat. These pin the session the window resolves and the
# scoped read that follows it.


def _desktop_api(monkeypatch):
    """A WorkspaceApi with no real model client and no usage warming."""
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    return workspace.WorkspaceApi()


class _ChatClient:
    """A stub chat client: an active transcript and an optional resumed pin."""

    def __init__(self, active="", resumed=False):
        self._active = active
        self._resumed = True if resumed else None

    def has_resumed_session(self) -> bool:
        return self._resumed is not None

    def active_session_path(self) -> str:
        return self._active


def test_view_session_prefers_the_resumed_chat(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-open"
    monkeypatch.setattr(api, "_client",
                        lambda: _ChatClient("/s/freeda-base.jsonl", resumed=True))

    # The resumed transcript wins over the open project conversation, matching
    # the session a chat turn is journaled under.
    assert api._live_view_session() == "freeda-base"


def test_view_session_falls_back_to_the_open_conversation(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-open"
    monkeypatch.setattr(api, "_client", lambda: _ChatClient("/s/freeda-base.jsonl"))

    assert api._live_view_session() == "conv-open"


def test_view_session_uses_the_code_conversation_in_code_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    from freeda_app.runtime import code_backend

    api = _desktop_api(monkeypatch)
    api._mode = "code"
    monkeypatch.setattr(api, "_client", lambda: None)
    monkeypatch.setattr(code_backend, "conversation", lambda: "conv-code")

    assert api._live_view_session() == "conv-code"


def test_view_session_uses_the_active_transcript_outside_code(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    api = _desktop_api(monkeypatch)
    api._mode = "chat"
    monkeypatch.setattr(api, "_client",
                        lambda: _ChatClient("/s/freeda-lmstudio.jsonl"))

    assert api._live_view_session() == "freeda-lmstudio"


def test_snapshot_does_not_adopt_another_chats_turn(monkeypatch, tmp_path):
    """A turn in another conversation reads idle, not the legacy document."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    other = live_turn.begin("secret other chat", "phone", "code", session="conv-other")
    live_turn.finish(other, "complete", reply="not here")
    # The legacy per-principal document still carries the other chat's turn.
    assert live_turn.snapshot()["prompt"] == "secret other chat"

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-mine"
    monkeypatch.setattr(api, "_client", lambda: None)

    assert api.live_turn_snapshot()["status"] == "idle"


def test_snapshot_reads_back_this_windows_own_turn(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    mine = live_turn.begin("my prompt", "desktop", "code", session="conv-mine")
    live_turn.event(mine, "text", {"text": "on it"})
    live_turn.finish(mine, "complete", reply="on it")

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-mine"
    monkeypatch.setattr(api, "_client", lambda: None)

    snap = api.live_turn_snapshot()
    assert snap["session"] == "conv-mine"
    assert snap["prompt"] == "my prompt"
    assert snap["reply"] == "on it"


def test_snapshot_honours_an_explicit_session(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("explicit", "phone", "code", session="conv-explicit")
    live_turn.finish(turn, "complete", reply="ok")

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-mine"
    monkeypatch.setattr(api, "_client", lambda: None)

    # A named session bypasses the window's own view.
    assert api.live_turn_snapshot("conv-explicit")["prompt"] == "explicit"


def test_since_reads_the_view_sessions_journal(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("p", "workspace", "code", session="conv-mine")
    live_turn.event(turn, "tool_start", {"name": "shell"})

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-mine"
    monkeypatch.setattr(api, "_client", lambda: None)

    records = api.live_turn_since()["records"]
    assert records[0]["type"] == "turn"
    assert records[-1]["type"] == "tool_start"


def test_claim_failure_falls_back_to_the_view_session(monkeypatch, tmp_path):
    """An unclaimable turn still returns this window's session, not another's."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    mine = live_turn.begin("p", "desktop", "code", session="conv-mine")
    live_turn.event(mine, "text", {"text": "working"})

    api = _desktop_api(monkeypatch)
    api._open_conv = "conv-mine"
    monkeypatch.setattr(api, "_client", lambda: None)

    result = api.live_turn_claim("not-a-turn-id")
    assert result["claimed"] is False
    assert result["turn"]["session"] == "conv-mine"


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


# -- stale turns: a driver that goes away must not read as running -----------
#
# An in-place restart (or a crash) replaces the process without returning through
# the stream's ``finally``, so a turn is left ``active`` in the snapshot with no
# one left to finish it. A reconnecting window then adopts it and shows a turn
# that never ends ("Live turn restored" forever). These pin the read-time
# reconcile that closes such a turn.


def _dead_pid() -> int:
    """A PID that has been reaped, so ``_driver_alive`` sees it as gone."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    pid = proc.pid
    proc.wait()
    return pid


def test_driver_alive_tracks_a_reaped_process():
    assert live_turn._driver_alive(_dead_pid()) is False
    assert live_turn._driver_alive(os.getpid()) is True
    # A malformed/absent pid is never treated as gone.
    assert live_turn._driver_alive(None) is True
    assert live_turn._driver_alive("not-a-pid") is True


def test_snapshot_reconciles_a_turn_whose_driver_exited(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    pid, now = _dead_pid(), time.time()

    live_turn._path().write_text(json.dumps({
        "id": "t1", "status": "active", "prompt": "half", "driver_pid": pid,
        "started_at": now, "updated_at": now,
    }))
    legacy = live_turn.snapshot()
    assert legacy["status"] == "error" and legacy["stale"] is True
    assert "interrupted" in legacy["error"]

    live_turn._append_records(live_turn._journal_path(None, "conv"), [{
        "at": now, "turn": "t2", "type": "turn", "id": "t2", "session": "conv",
        "status": "active", "started_at": now, "driver_pid": pid,
    }])
    scoped = live_turn.snapshot(session="conv")
    assert scoped["status"] == "error" and scoped["stale"] is True

    # The reconcile is persisted, so any other reader agrees and a live turn is
    # never left active in the stored record.
    assert json.loads(live_turn._path().read_text())["status"] == "error"
    assert live_turn.snapshot(session="conv")["status"] == "error"


def test_snapshot_leaves_a_live_driver_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    turn = live_turn.begin("working", "workspace", "code", session="conv")
    live_turn.event(turn, "text", {"text": "on it"})

    # The driving process here (pytest) is alive, so the turn stays active and is
    # never rewritten by a read.
    assert live_turn.snapshot()["status"] == "active"
    assert live_turn.snapshot(session="conv")["status"] == "active"
    assert json.loads(live_turn._path().read_text())["status"] == "active"


def test_legacy_turn_without_a_pid_is_reconciled_when_quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    # A turn written before ``driver_pid`` existed, long since abandoned.
    live_turn._path().write_text(json.dumps({
        "id": "legacy-1", "status": "active", "prompt": "old",
        "started_at": time.time() - 10_000, "updated_at": time.time() - 10_000,
    }))
    snap = live_turn.snapshot()
    assert snap["status"] == "error" and snap["stale"] is True


def test_snapshot_reconciles_a_turn_stranded_by_a_same_pid_restart(tmp_path, monkeypatch):
    """An in-place restart keeps the PID, so the dead image cannot be signalled.

    What it leaves is an active turn that names this PID as its driver yet is not
    in this process's live registry; a reader must treat that as finished.
    """
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    now = time.time()
    live_turn._path().write_text(json.dumps({
        "id": "stranded-1", "status": "active", "prompt": "old",
        "driver_pid": os.getpid(), "updated_at": now,
    }))
    assert live_turn.snapshot()["status"] == "error"

    live_turn._append_records(live_turn._journal_path(None, "conv"), [{
        "at": now, "turn": "stranded-2", "type": "turn", "id": "stranded-2",
        "session": "conv", "status": "active", "started_at": now,
        "driver_pid": os.getpid(),
    }])
    assert live_turn.snapshot(session="conv")["status"] == "error"
    assert json.loads(live_turn._path().read_text())["status"] == "error"
    # The journal got a persisted finish, so the phone's fold agrees too.
    assert '"type":"finish"' in live_turn._journal_path(None, "conv").read_text()


def test_finish_all_local_closes_every_registered_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    first = live_turn.begin("a", "workspace", "code", session="conv-a")
    second = live_turn.begin("b", "workspace", "code", session="conv-b")

    # The registry is module-level and older tests may leave turns in it, so
    # assert on our two turns and that the second pass is a clean no-op.
    closed = live_turn.finish_all_local("stopped", note="the workspace restarted")
    assert closed >= 2
    assert first not in live_turn._TURN_PATHS and second not in live_turn._TURN_PATHS
    snap_a = live_turn.snapshot(session="conv-a")
    assert snap_a["status"] == "stopped"
    # A planned restart leaves a neutral note, never an error.
    assert "workspace restarted" in snap_a.get("note", "")
    assert not snap_a.get("error")
    assert live_turn.snapshot(session="conv-b")["status"] == "stopped"
    assert live_turn.finish_all_local("stopped") == 0


def test_workspace_closes_its_turns_before_a_restart(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    from freeda_app.runtime import code_backend
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(code_backend, "conversation_for",
                        lambda backend, session_id: "")
    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    # A turn that never ends: the wait is capped, then the turn is closed after
    # a bounded cleanup interval that asks the turn to stop first (incident 009).
    monkeypatch.setattr(workspace, "RESTART_MAX_WAIT", 0.15)
    monkeypatch.setattr(workspace, "_RESTART_CLEANUP_WAIT", 0.05)
    monkeypatch.setattr(workspace, "_RESTART_POLL", 0.05)

    api = workspace.WorkspaceApi()
    api._live_publish("ses-native-2", "session.execution.started", {"sessionID": "ses-native-2"})
    api._live_publish("ses-native-2", "session.text.delta",
                      {"sessionID": "ses-native-2", "delta": "mid-turn"})
    assert live_turn.snapshot(session="ses-native-2")["status"] == "active"

    api.finish_live_turns_for_restart()
    snap = live_turn.snapshot(session="ses-native-2")
    assert snap["status"] == "stopped"
    # A restart is a planned end: a neutral note, not an error.
    assert "restart" in snap.get("note", "")
    assert not snap.get("error")


def test_workspace_restart_waits_for_a_running_turn(monkeypatch, tmp_path):
    """A restart lets the running turn finish (so nothing is lost), then proceeds.

    Cutting a turn mid-stream is what lost its reply and its reasoning/tool
    events; the restart now waits for the turn to end and be logged, then re-execs.
    """
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    from freeda_app.runtime import code_backend
    import threading
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(code_backend, "conversation_for",
                        lambda backend, session_id: "")
    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    monkeypatch.setattr(workspace, "_RESTART_POLL", 0.02)
    monkeypatch.setattr(workspace, "RESTART_MAX_WAIT", 30.0)

    api = workspace.WorkspaceApi()
    api._live_publish("ses-wait", "session.execution.started", {"sessionID": "ses-wait"})
    assert api._live_turn_id

    done = threading.Event()

    def finish_turn():
        time.sleep(0.12)
        api._live_turn_finish("complete")
        done.set()

    finisher = threading.Thread(target=finish_turn, daemon=True)
    finisher.start()
    api.finish_live_turns_for_restart()
    # The restart unblocks the moment the turn's id clears, which is *before*
    # ``live_turn.finish()`` and ``done.set()`` complete on the finishing thread.
    # Join it so the assertion is deterministic under load; the status check below
    # still proves the restart waited for the turn instead of rewriting it.
    finisher.join(timeout=5)
    assert done.is_set()
    # The turn ended on its own; the restart did not rewrite it as stopped.
    assert live_turn.snapshot(session="ses-wait")["status"] == "complete"


def test_a_planned_finish_keeps_a_note_separate_from_an_error(tmp_path, monkeypatch):
    """A neutral note closes a turn without reading to the owner as a failure."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    tid = live_turn.begin("hi", "workspace", "chat")
    live_turn.finish(tid, "stopped", note="the workspace restarted")

    snap = live_turn.snapshot()
    assert snap["status"] == "stopped"
    assert snap["note"] == "the workspace restarted"
    assert not snap.get("error")


def test_snapshot_publishes_an_explicit_phase(tmp_path, monkeypatch):
    """Every reader gets the same status, derived from the journal records."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))

    tid = live_turn.begin("go", "phone", "code")
    assert live_turn.snapshot()["phase"] == "thinking"

    live_turn.event(tid, "reasoning", {"text": "weighing it"})
    snap = live_turn.snapshot()
    assert snap["phase"] == "reasoning"
    assert snap["activity"]["label"] == "Reasoning"

    live_turn.event(tid, "tool_start",
                    {"name": "shell", "args": {"cmd": "pytest -q"}})
    snap = live_turn.snapshot()
    assert snap["phase"] == "tool"
    assert snap["activity"]["label"] == "Running a command"
    assert snap["activity"]["detail"] == "pytest -q"

    live_turn.event(tid, "text", {"text": "done"})
    live_turn.event(tid, "state", {"name": "responding"})
    assert live_turn.snapshot()["phase"] == "responding"

    live_turn.finish(tid, "complete", reply="done")
    snap = live_turn.snapshot()
    assert snap["phase"] == "complete"
    assert snap["activity"]["label"] == "Completed"


def test_a_tool_file_detail_is_just_the_file_name(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    tid = live_turn.begin("go", "phone", "code")
    live_turn.event(tid, "tool_start",
                    {"name": "read", "args": {"path": "/repo/docs/plan.md"}})
    snap = live_turn.snapshot()
    assert snap["activity"]["label"] == "Reading a file"
    assert snap["activity"]["detail"] == "plan.md"


def test_a_finished_session_turn_keeps_the_end_phase(tmp_path, monkeypatch):
    """The fold must not leave the last tool's phase on a finished turn."""
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    tid = live_turn.begin("go", "phone", "code", session="conv-phase")
    live_turn.event(tid, "tool_start", {"name": "shell", "args": {"cmd": "ls"}})
    live_turn.finish(tid, "complete", reply="ok")

    snap = live_turn.snapshot(session="conv-phase")
    assert snap["status"] == "complete"
    assert snap["phase"] == "complete"
    assert snap["activity"]["label"] == "Completed"


def test_stale_turn_carries_interrupted_recovery_into_history(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    pid, now = _dead_pid(), time.time()
    live_turn._append_records(live_turn._journal_path(None, "conv"), [{
        "at": now, "turn": "t1", "type": "turn", "id": "t1", "session": "conv",
        "mode": "code", "status": "active", "started_at": now, "driver_pid": pid,
    }])

    snap = live_turn.snapshot(session="conv")
    assert snap["status"] == "error"
    assert snap["recovery"]["category"] == "interrupted"
    # The persisted finish keeps the card, so a later history fold shows it too.
    (turn,) = live_turn.session_history(None, "conv")
    assert turn["status"] == "error" and turn["recovery"]["category"] == "interrupted"


def test_reading_a_turn_while_its_driver_writes_does_not_deadlock(tmp_path, monkeypatch):
    """`elsewhere` reconciling this process's turn must not invert lock order with `event`."""
    import threading

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    turn = live_turn.begin("hi", "phone", "code", session="conv")
    real = live_turn._reconcile

    def slow_reconcile(data):
        time.sleep(0.3)
        return real(data)

    monkeypatch.setattr(live_turn, "_reconcile", slow_reconcile)
    reader = threading.Thread(target=live_turn.elsewhere, args=(None, "other"), daemon=True)
    reader.start()
    time.sleep(0.1)
    writer = threading.Thread(target=live_turn.event,
                              args=(turn, "tool_start", {"name": "shell"}), daemon=True)
    writer.start()
    reader.join(5)
    writer.join(5)
    assert not reader.is_alive() and not writer.is_alive()
    live_turn.finish(turn, "complete")
