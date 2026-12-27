"""Live-turn session views: resumed-chat preference, snapshot scoping\nand per-window turn adoption. Split from test_live_turn.py.\n"""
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


class _ChatClient:
    """A stub chat client: an active transcript and an optional resumed pin."""

    def __init__(self, active="", resumed=False):
        self._active = active
        self._resumed = True if resumed else None

    def has_resumed_session(self) -> bool:
        return self._resumed is not None

    def active_session_path(self) -> str:
        return self._active


def _desktop_api(monkeypatch):
    """A WorkspaceApi with no real model client and no usage warming."""
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    return workspace.WorkspaceApi()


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
