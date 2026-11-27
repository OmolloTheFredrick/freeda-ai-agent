"""Backfill a code turn the conversation log lost (incident 005).

A code turn writes its user row before it runs and its assistant row only when
it succeeds. A turn that errors, is stopped, or is cut by a restart therefore
leaves the prompt with nothing under it, and the calls, responses and events it
streamed vanish from history. The session journal kept the turn, so
``live_turn.recover_turns`` refolds it onto the log on read.
"""
from __future__ import annotations

import pytest

import live_turn


@pytest.fixture(autouse=True)
def _live_state(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    yield


def _user(backend: str = "opencode") -> dict:
    return {"backend": backend, "role": "user", "content": "do the thing"}


def _begin(session: str = "c-1") -> str:
    return str(live_turn.begin("do the thing", "desktop", "code", session=session))


def test_recovers_a_finished_turn_missing_from_the_log():
    turn = _begin()
    live_turn.event(turn, "reasoning", {"text": "weighing it"})
    live_turn.event(turn, "tool_start", {"name": "shell", "args": {"cmd": "ls"}, "call_id": "1"})
    live_turn.event(turn, "tool_end", {"name": "shell", "call_id": "1", "result": "ok"})
    live_turn.event(turn, "text", {"text": "all done"})
    live_turn.finish(turn, "complete", reply="all done")

    rows = live_turn.recover_turns(None, "c-1", [_user()])

    assert len(rows) == 2
    assistant = rows[1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == "all done"
    assert assistant["recovered"] is True
    assert assistant["tools"] == ["shell"]
    kinds = [b["type"] for b in assistant["blocks"]]
    assert "reasoning" in kinds and "tool" in kinds and "text" in kinds


def test_does_not_duplicate_a_recorded_turn():
    turn = _begin()
    live_turn.event(turn, "text", {"text": "all done"})
    live_turn.finish(turn, "complete", reply="all done")

    rows = [_user(), {"backend": "opencode", "role": "assistant", "content": "all done"}]
    assert live_turn.recover_turns(None, "c-1", rows) == rows


def test_recovers_and_reconciles_an_orphan_turn():
    turn = _begin()
    live_turn.event(turn, "tool_start", {"name": "shell", "args": {"cmd": "ls"}})
    # A restart stranded the turn: same driver pid, but not in flight any more.
    live_turn._TURN_PATHS.pop(turn, None)

    rows = live_turn.recover_turns(None, "c-1", [_user()])

    assert len(rows) == 2
    labels = [b.get("label") for b in rows[1]["blocks"]]
    assert "Stopped" in labels
    finishes = [line for line in live_turn._read_journal(live_turn._journal_path(None, "c-1"))
                if line.get("type") == "finish"]
    assert finishes and finishes[-1]["status"] == "stopped"


def test_a_stopped_turn_falls_back_to_its_streamed_text():
    turn = _begin()
    live_turn.event(turn, "text", {"text": "half an answer"})
    live_turn.finish(turn, "stopped")

    rows = live_turn.recover_turns(None, "c-1", [_user()])

    # ``reply`` is empty on a stop; the bubble must still show what streamed.
    assert rows[1]["content"] == "half an answer"


def test_skips_a_turn_still_in_flight():
    turn = _begin()
    live_turn.event(turn, "text", {"text": "still working"})
    assert live_turn.recover_turns(None, "c-1", [_user()]) == [_user()]
    live_turn.finish(turn, "complete", reply="still working")


def test_aligns_the_lost_turn_to_the_last_user_row():
    first = _begin(session="c-2")
    live_turn.event(first, "text", {"text": "one done"})
    live_turn.finish(first, "complete", reply="one done")
    second = _begin(session="c-2")
    live_turn.event(second, "text", {"text": "two done"})
    live_turn.finish(second, "complete", reply="two done")

    rows = [{"backend": "opencode", "role": "user", "content": "one"},
            {"backend": "opencode", "role": "assistant", "content": "one done"},
            {"backend": "opencode", "role": "user", "content": "two"}]
    out = live_turn.recover_turns(None, "c-2", rows)

    assert [r["role"] for r in out] == ["user", "assistant", "user", "assistant"]
    assert out[-1]["content"] == "two done"


def test_no_journal_leaves_the_rows_untouched():
    rows = [_user()]
    assert live_turn.recover_turns(None, "does-not-exist", rows) == rows


def test_workspace_routes_history_through_the_recovery():
    import workspace

    turn = _begin()
    live_turn.event(turn, "text", {"text": "recovered reply"})
    live_turn.finish(turn, "complete", reply="recovered reply")

    out = workspace.WorkspaceApi._recover_lost_turn("c-1", [_user()])
    assert len(out) == 2 and out[1]["content"] == "recovered reply"


def test_phone_history_recovers_a_stopped_turn(monkeypatch):
    import code_backend
    import mobile_bridge as mb

    turn = _begin()
    live_turn.event(turn, "tool_start", {"name": "shell", "args": {"cmd": "ls"}})
    live_turn.event(turn, "text", {"text": "half an answer"})
    live_turn.finish(turn, "stopped")

    class _Client:
        def _code_conversation(self):
            return "c-1"

    monkeypatch.setattr(mb, "client", _Client())
    monkeypatch.setattr(code_backend, "_load_sessions", lambda: {})
    monkeypatch.setattr(code_backend, "read_turns", lambda conv: [_user()])

    rows = mb.chat_history("code")

    assert [r["role"] for r in rows] == ["user", "assistant"]
    assert rows[1]["text"] == "half an answer"
    assert rows[1]["turn"]["tools"] == ["shell"]
