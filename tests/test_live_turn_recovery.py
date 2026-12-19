"""Backfill a code turn the conversation log lost (incident 005).

A code turn writes its user row before it runs and its assistant row only when
it succeeds. A turn that errors, is stopped, or is cut by a restart therefore
leaves the prompt with nothing under it, and the calls, responses and events it
streamed vanish from history. The session journal kept the turn, so
``live_turn.recover_turns`` refolds it onto the log on read.
"""
from __future__ import annotations

import os
import importlib.util
from pathlib import Path

import pytest

from freeda_app.runtime import live_turn


@pytest.fixture(autouse=True)
def _live_state(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    yield


def _user(backend: str = "opencode") -> dict:
    return {"backend": backend, "role": "user", "content": "do the thing"}


def _begin(session: str = "c-1", prompt: str = "do the thing") -> str:
    return str(live_turn.begin(prompt, "desktop", "code", session=session))


def _improved_workspace():
    source = Path(__file__).resolve().parents[1] / "app" / "freeda_app" / "surfaces" / "workspace-improved.py"
    spec = importlib.util.spec_from_file_location("workspace_improved_recovery_test", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    assert "Failed" in labels
    finishes = [line for line in live_turn._read_journal(live_turn._journal_path(None, "c-1"))
                if line.get("type") == "finish"]
    assert finishes and finishes[-1]["status"] == "error"


def test_a_stopped_turn_never_promotes_narration_to_the_answer():
    turn = _begin()
    live_turn.event(turn, "text", {"text": "half an answer"})
    live_turn.finish(turn, "stopped")

    rows = live_turn.recover_turns(None, "c-1", [_user()])

    # ``reply`` is empty on a stop; what streamed is narration, not an answer.
    # It stays out of the bubble (and out of the text blocks the transcript would
    # promote) so a cut turn can never come back showing "Now I'll edit...".
    assert rows[1]["content"] == "Turn stopped"
    assert not [b for b in rows[1]["blocks"] if b.get("type") == "text"]
    assert [b["label"] for b in rows[1]["blocks"]
            if b.get("type") == "event"] == ["Stopped"]


def test_skips_a_turn_still_in_flight():
    turn = _begin()
    live_turn.event(turn, "text", {"text": "still working"})
    assert live_turn.recover_turns(None, "c-1", [_user()]) == [_user()]
    live_turn.finish(turn, "complete", reply="still working")


def test_aligns_each_lost_turn_to_its_own_prompt():
    first = _begin(session="c-2", prompt="one")
    live_turn.event(first, "text", {"text": "one done"})
    live_turn.finish(first, "complete", reply="one done")
    second = _begin(session="c-2", prompt="two")
    live_turn.event(second, "text", {"text": "two done"})
    live_turn.finish(second, "complete", reply="two done")

    rows = [{"backend": "opencode", "role": "user", "content": "one"},
            {"backend": "opencode", "role": "assistant", "content": "one done"},
            {"backend": "opencode", "role": "user", "content": "two"}]
    out = live_turn.recover_turns(None, "c-2", rows)

    assert [r["role"] for r in out] == ["user", "assistant", "user", "assistant"]
    assert out[-1]["content"] == "two done"


def test_an_extra_user_row_does_not_shift_the_recovered_turn():
    """A prompt the journal never saw must not move a recovered answer to it.

    The log can hold user rows with no journalled turn (another surface, an
    interrupted upload, an older release). Aligning from the end of both lists
    used to pair a finished turn with the wrong prompt, so the phone showed a
    completed answer under the newest prompt while that turn was still running.
    """
    first = _begin(session="c-3", prompt="one")
    live_turn.event(first, "text", {"text": "one done"})
    live_turn.finish(first, "complete", reply="one done")
    second = _begin(session="c-3", prompt="two")
    live_turn.event(second, "text", {"text": "two done"})
    live_turn.finish(second, "complete", reply="two done")

    rows = [{"backend": "opencode", "role": "user", "content": "older prompt"},
            {"backend": "opencode", "role": "user", "content": "one"},
            {"backend": "opencode", "role": "assistant", "content": "one done"},
            {"backend": "opencode", "role": "user", "content": "two"}]
    out = live_turn.recover_turns(None, "c-3", rows)

    # The recovered answer stays under "two"; the extra first prompt gets nothing.
    assert [r["role"] for r in out] == [
        "user", "user", "assistant", "user", "assistant"]
    assert out[1]["content"] == "one"
    assert out[-1]["content"] == "two done"
    assert not out[0].get("recovered")


def test_another_turns_finish_does_not_end_a_running_turn():
    """The stale-turn reaper's finish for an old turn must not stop this one.

    One journal file interleaves every turn's records. A reconcile appends a
    ``finish`` for an old turn while a new turn streams; folding applied it to
    the newest turn, so history synthesized a "completed" answer mid-run.
    """
    turn = _begin(session="c-4", prompt="still running")
    live_turn.event(turn, "text", {"text": "half way"})
    journal = live_turn._journal_path(None, "c-4")
    live_turn._append_records(journal, [{
        "at": 1.0, "turn": "an-older-turn", "type": "finish",
        "status": "stopped", "finished_at": 1.0,
    }])

    snap = live_turn.snapshot(None, "c-4")
    assert snap["status"] == "active"
    assert not snap.get("reply")
    # Recovery leaves the in-flight turn's prompt alone.
    rows = [{"backend": "opencode", "role": "user", "content": "still running"}]
    assert live_turn.recover_turns(None, "c-4", rows) == rows

    live_turn.finish(turn, "complete", reply="the real answer")
    snap = live_turn.snapshot(None, "c-4")
    assert snap["status"] == "complete"


def test_another_turns_finish_does_not_hide_a_finished_turns_reply():
    """A completed turn keeps its reply even when old turns finish after it."""
    turn = _begin(session="c-5", prompt="asked")
    live_turn.event(turn, "text", {"text": "narration, not the answer"})
    live_turn.finish(turn, "complete", reply="the real answer")
    journal = live_turn._journal_path(None, "c-5")
    live_turn._append_records(journal, [{
        "at": 2.0, "turn": "an-older-turn", "type": "finish",
        "status": "stopped", "finished_at": 2.0,
    }])

    snap = live_turn.snapshot(None, "c-5")
    assert snap["status"] == "complete"
    assert snap["reply"] == "the real answer"
    rows = live_turn.recover_turns(
        None, "c-5", [{"backend": "opencode", "role": "user", "content": "asked"}])
    assert rows[1]["content"] == "the real answer"


def test_no_journal_leaves_the_rows_untouched():
    rows = [_user()]
    assert live_turn.recover_turns(None, "does-not-exist", rows) == rows


def test_a_stale_turns_end_is_recorded_once_not_once_per_read():
    """A stale turn's ``finish`` is appended once, not on every history read.

    ``_persist_finish`` writes the end at the journal's tail, but ``_split_turns``
    groups records by position, so the record never lands in the segment of the
    turn it names. Folding that turn read ``active`` again and re-persisted its
    end on every ``recover_turns`` call -- 41 copies of one record by 2026-11-28.
    """
    journal = live_turn._journal_path(None, "c-6")
    live_turn._append_records(journal, [{
        "at": 1.0, "turn": "abandoned", "type": "turn", "id": "abandoned",
        "session": "c-6", "prompt": "abandoned", "source": "workspace",
        "origin": "workspace", "owner": "workspace", "mode": "code",
        "status": "active", "started_at": 1.0, "driver_pid": os.getpid(),
    }])
    rows = [{"backend": "opencode", "role": "user", "content": "abandoned"}]

    for _ in range(3):
        live_turn.recover_turns(None, "c-6", rows)

    finishes = [line for line in live_turn._read_journal(journal)
                if line.get("type") == "finish"
                and str(line.get("turn")) == "abandoned"]
    assert len(finishes) == 1


def test_workspace_routes_history_through_the_recovery():
    from freeda_app.surfaces import workspace

    turn = _begin()
    live_turn.event(turn, "text", {"text": "recovered reply"})
    live_turn.finish(turn, "complete", reply="recovered reply")

    out = workspace.WorkspaceApi._recover_lost_turn("c-1", [_user()])
    assert len(out) == 2 and out[1]["content"] == "recovered reply"


def test_open_project_session_returns_recovered_canonical_rows(monkeypatch):
    """The desktop project-session path must render journal recovery too.

    Historically this path synced native OpenCode messages into the canonical
    log, but returned the native page directly. The phone therefore showed the
    failed turn after restart while the improved desktop did not.
    """
    from freeda_app.runtime import code_backend
    workspace_improved = _improved_workspace()

    turn = _begin(prompt="How far has the code mode improvements gone?")
    live_turn.event(turn, "reasoning", {"text": "checking the current state"})
    live_turn.event(turn, "tool_start", {"name": "read", "args": {"path": "a.py"}})
    live_turn.finish(turn, "error", error="request timed out")

    class _Projects:
        def session_transcript(self, session_id):
            assert session_id == "native-1"
            return {"ok": True, "session": {"id": session_id, "title": "Default Session"},
                    "items": [{"kind": "user", "text": "stale native-only page"}]}

        def native_rows(self, messages):
            return []

        def cached_messages(self, session_id):
            return []

    api = workspace_improved.ImprovedApi.__new__(workspace_improved.ImprovedApi)
    api._lock = __import__("threading").Lock()
    api._active = False
    api._opencode_projects = _Projects()
    api._continue_code = lambda conv: None
    api._log = lambda message: None
    api._restore_mode = lambda key: None
    captured = {}

    def _page(rows, cursor=0, turns_per_page=8, conversation=""):
        captured["rows"] = rows
        captured["conversation"] = conversation
        items = [{"kind": "user", "text": row["content"]}
                 if row.get("role") == "user" else
                 {"kind": "error", "message": row["content"]}
                 for row in rows]
        return {"items": items,
                "cursor": len(rows), "has_more": False, "loaded_messages": len(rows)}

    api._conversation_page = _page
    monkeypatch.setattr(workspace_improved.workspace, "_usage_context", lambda *args: {})
    monkeypatch.setattr(code_backend, "adopt", lambda *args: ("c-1", False))
    monkeypatch.setattr(code_backend, "sync_native", lambda *args: 0)
    monkeypatch.setattr(code_backend, "read_turns", lambda conv: [
        {"backend": "opencode", "role": "user", "content": "older prompt", "ts": 1},
        {"backend": "opencode", "role": "assistant", "content": "older reply", "ts": 2},
    ])

    result = api.open_project_session("native-1", "/tmp/project")

    assert result["ok"] is True
    assert result["session"]["id"] == "conv:c-1"
    assert result["conversation"] == "c-1"
    assert result["items"][-2]["text"] == "How far has the code mode improvements gone?"
    assert result["items"][-1]["kind"] == "error"
    assert captured["conversation"] == "c-1"
    assert [row["role"] for row in captured["rows"]] == [
        "user", "assistant", "user", "assistant"]
    assert any(block.get("type") == "reasoning"
               for block in captured["rows"][-1]["blocks"])


def test_desktop_recovery_restores_prompt_when_append_failed_before_transcript():
    """A journalled failed turn can be missing its user row as well as its reply."""
    workspace_improved = _improved_workspace()

    turn = _begin(prompt="How far has the code mode improvements gone?")
    live_turn.event(turn, "reasoning", {"text": "checking the recent changes"})
    live_turn.finish(turn, "error", error="append_turn failed")
    rows = [
        {"backend": "opencode", "role": "user", "content": "an earlier prompt", "ts": 1},
        {"backend": "opencode", "role": "assistant", "content": "earlier answer", "ts": 2},
    ]

    restored = workspace_improved.ImprovedApi._restore_missing_project_prompts("c-1", rows)
    recovered = workspace_improved.ImprovedApi._recover_lost_turn("c-1", restored)

    assert [row["role"] for row in recovered] == ["user", "assistant", "user", "assistant"]
    assert recovered[2]["content"] == "How far has the code mode improvements gone?"
    assert recovered[2]["recovered"] is True
    assert recovered[3]["recovered"] is True
    assert any(block.get("type") == "reasoning" for block in recovered[3]["blocks"])


