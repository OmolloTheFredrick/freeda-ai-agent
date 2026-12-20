"""Mobile-side turn recovery: phone history rebuilds, paging, and the\nrecovery status surviving live/history refreshes. Split from\ntest_live_turn_recovery.py (the desktop/journal half stays there).\n"""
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


def test_phone_history_recovers_a_stopped_turn(monkeypatch):
    from freeda_app.runtime import code_backend
    from freeda_app.bridges import mobile_bridge as mb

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
    assert rows[1]["text"] == "Turn stopped"
    assert "half an answer" not in rows[1]["text"]
    assert rows[1]["turn"]["tools"] == ["shell"]


def test_mobile_history_pages_are_eight_whole_turns(monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    rows = []
    for index in range(17):
        rows.append({"role": "user", "text": f"prompt {index}", "history_id": f"u{index}"})
        rows.append({"role": "assistant", "text": f"answer {index}", "history_id": f"a{index}"})

    def read_history(mode, limit=30, session=""):
        assert mode == "code"
        assert limit == 0
        assert session == "conv:target-session"
        return list(rows)

    monkeypatch.setattr(mb, "chat_history", read_history)
    newest = mb.chat_history_page("code", session="conv:target-session")
    older = mb.chat_history_page("code", cursor=newest["cursor"],
                                 session="conv:target-session")
    oldest = mb.chat_history_page("code", cursor=older["cursor"],
                                  session="conv:target-session")

    assert [row["text"] for row in newest["messages"] if row["role"] == "user"] == [
        f"prompt {index}" for index in range(9, 17)
    ]
    assert [row["text"] for row in older["messages"] if row["role"] == "user"] == [
        f"prompt {index}" for index in range(1, 9)
    ]
    assert [row["text"] for row in oldest["messages"] if row["role"] == "user"] == ["prompt 0"]
    assert newest["has_more"] and older["has_more"] and not oldest["has_more"]
    assert newest["session"] == "conv:target-session"


def test_mobile_recovery_status_survives_live_and_history_refreshes(monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("recover this request", "desktop", "code", session="session-recovery")
    live_turn.finish(turn_id, "error", error="APIError: request timed out after 600s")
    failed = live_turn.snapshot(None, "session-recovery")
    assert failed["recovery"]["cleanup"] == "unknown"

    # Each poll starts from the unchanged failure-time snapshot. The bridge
    # must recompute the status instead of returning that stale metadata.
    for _ in range(2):
        checked = mb._refresh_turn_recovery(
            live_turn.snapshot(None, "session-recovery"), "session-recovery")
        assert checked["recovery"]["cleanup"] == "confirmed_stopped"
        assert {action["id"] for action in checked["recovery"]["actions"]} >= {"continue", "retry"}

    # A separate chat becoming active does not make this failed turn's stopped
    # work active again; starter actions retain their own global busy guard.
    monkeypatch.setattr(mb, "any_turn_active", lambda: True)
    checked = mb._refresh_turn_recovery(
        live_turn.snapshot(None, "session-recovery"), "session-recovery")
    assert checked["recovery"]["cleanup"] == "confirmed_stopped"
    monkeypatch.setattr(mb, "any_turn_active", lambda: False)

    checked = mb._refresh_turn_recovery(
        live_turn.snapshot(None, "session-recovery"), "session-recovery")
    assert live_turn.record_recovery_status(
        turn_id, checked["recovery"], session="session-recovery")
    assert live_turn.snapshot(None, "session-recovery")["recovery"]["cleanup"] == "confirmed_stopped"

    # A temporary inconclusive read for the same terminal turn must not revoke
    # the confirmation the user just saved.
    saved = live_turn.snapshot(None, "session-recovery")
    monkeypatch.setattr(live_turn, "work_stopped", lambda *_: (False, saved))
    refreshed = mb._refresh_turn_recovery(saved, "session-recovery")
    assert refreshed["recovery"]["cleanup"] == "confirmed_stopped"
    history_turn = live_turn.session_history(None, "session-recovery")[-1]
    history_turn = mb._merge_journal_turn({"mode": "code"}, history_turn)
    assert history_turn["id"] == turn_id
    assert history_turn["recovery"]["cleanup"] == "confirmed_stopped"
    assert {action["id"] for action in history_turn["recovery"]["actions"]} >= {"continue", "retry"}


def test_late_duplicate_finish_does_not_erase_recovery_status(monkeypatch):
    from freeda_app.runtime import turn_recovery

    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("recover this request", "desktop", "code", session="late-finish")
    live_turn.finish(turn_id, "error", error="request timed out")
    failed = live_turn.snapshot(None, "late-finish")
    confirmed = turn_recovery.after_status(failed["recovery"], stopped=True)
    assert live_turn.record_recovery_status(turn_id, confirmed, session="late-finish")

    # A second finish record may be appended late by another reconciler. The
    # newer status observation must remain the effective state after folding.
    live_turn._append_records(live_turn._journal_path(None, "late-finish"), [{
        "type": "finish", "turn": turn_id, "status": "error",
        "error": "request timed out", "recovery": failed["recovery"],
    }])

    refreshed = live_turn.snapshot(None, "late-finish")
    assert refreshed["recovery"]["cleanup"] == "confirmed_stopped"
    assert {action["id"] for action in refreshed["recovery"]["actions"]} >= {"continue", "retry"}


def test_mobile_live_session_key_resolves_to_workspace_journal(monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    assert mb._live_session({"session": "conv:code-conversation"}) == "code-conversation"
    assert mb._live_session({"session": "chat:chat-transcript.jsonl"}) == "chat-transcript.jsonl"


def test_mobile_history_restores_missing_failed_turn_at_its_original_position(monkeypatch):
    from freeda_app.runtime import live_turn
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.runtime import prompt_store

    monkeypatch.setattr(live_turn, "session_history", lambda *_: [{
        "id": "old-failure", "prompt": "missing old prompt", "status": "error",
        "started_at": 50, "finished_at": 60, "error": "old failure",
    }])
    monkeypatch.setattr(prompt_store, "load", lambda *_: {})
    monkeypatch.setattr(prompt_store, "backfill_legacy", lambda *_: None)
    rows = [
        {"role": "user", "text": "newer prompt", "_ts": 100},
        {"role": "assistant", "text": "newer answer", "_ts": 110,
         "turn": {"ts": 110}},
    ]

    mb._backfill_journal_turns(rows, "code", "session")

    assert [(row["role"], row["text"]) for row in rows] == [
        ("user", "missing old prompt"), ("assistant", ""),
        ("user", "newer prompt"), ("assistant", "newer answer"),
    ]
    assert rows[1]["turn"]["status"] == "error"


def test_session_history_keeps_every_turn_and_delayed_finish():
    first = _begin(prompt="first")
    live_turn.event(first, "reasoning", {"text": "thinking through it"})
    live_turn.event(first, "tool_start", {"name": "read", "args": {"path": "a.py"}})
    second = _begin(prompt="second")
    live_turn.event(second, "route", {"label": "main model"})
    # The older turn's finish may arrive after a newer turn has started.
    live_turn.finish(first, "complete", reply="first done")
    live_turn.finish(second, "complete", reply="second done")

    turns = live_turn.session_history(None, "c-1")

    assert [turn["prompt"] for turn in turns] == ["first", "second"]
    assert [turn["status"] for turn in turns] == ["complete", "complete"]
    assert turns[0]["blocks"][0] == {"kind": "reasoning", "text": "thinking through it"}
    assert turns[0]["blocks"][1]["kind"] == "tool"
    assert turns[1]["blocks"][0]["kind"] == "route"
    assert not [event for event in turns[0]["events"] if event["type"] == "turn"]


def test_phone_history_backfills_full_turn_timeline(monkeypatch):
    from freeda_app.runtime import code_backend
    from freeda_app.bridges import mobile_bridge as mb

    turn = _begin()
    live_turn.event(turn, "route", {"label": "code model"})
    live_turn.event(turn, "model_selected", {"model": "provider/model"})
    live_turn.event(turn, "reasoning", {"text": "I should inspect the file."})
    live_turn.event(turn, "text", {"text": "Reading the file first."})
    live_turn.event(turn, "tool_start", {"name": "read", "args": {"path": "a.py"}})
    live_turn.event(turn, "tool_end", {"name": "read", "result": "file contents"})
    live_turn.event(turn, "text", {"text": "The fix is complete."})
    live_turn.finish(turn, "complete", reply="The fix is complete.")

    class _Client:
        def _code_conversation(self):
            return "c-1"

    monkeypatch.setattr(mb, "client", _Client())
    monkeypatch.setattr(code_backend, "_load_sessions", lambda: {})
    monkeypatch.setattr(code_backend, "read_turns", lambda _conv: [
        _user(), {"backend": "opencode", "role": "assistant", "content": "The fix is complete."},
    ])

    rows = mb.chat_history("code")
    history_turn = rows[1]["turn"]

    assert [block["kind"] for block in history_turn["blocks"]] == [
        "route", "event", "reasoning", "text", "tool",
    ]
    assert [event["type"] for event in history_turn["events"]] == [
        "route", "model_selected", "tool_start", "tool_end",
    ]
    assert history_turn["blocks"][3]["text"] == "Reading the file first."
    assert history_turn["blocks"][4]["result"] == "file contents"


def test_phone_chat_mode_also_backfills_turn_events(tmp_path, monkeypatch):
    import json
    from freeda_app.bridges import mobile_bridge as mb

    session_path = tmp_path / "session-1.jsonl"
    session_path.write_text("\n".join(json.dumps(row) for row in (
        {"ts": 100, "message": {"role": "user", "content": "do the thing"}},
        {"ts": 105, "message": {"role": "assistant", "content": "finished"}},
    )), encoding="utf-8")
    turn = str(live_turn.begin("do the thing", "desktop", "chat", session="session-1"))
    live_turn.event(turn, "reasoning", {"text": "Thinking."})
    live_turn.event(turn, "notice", {"label": "Saved context", "detail": "Loaded notes."})
    live_turn.event(turn, "tool_start", {"name": "memory_search", "args": {"query": "x"}})
    live_turn.event(turn, "tool_end", {"name": "memory_search", "result": ["one", "two"]})
    live_turn.finish(turn, "complete", reply="finished")

    class _Client:
        def sync_shared_chat(self):
            pass

        def active_session_path(self):
            return str(session_path)

    monkeypatch.setattr(mb, "client", _Client())

    rows = mb.chat_history("chat")

    assert rows[1]["turn"]["blocks"][0]["kind"] == "reasoning"
    assert rows[1]["turn"]["blocks"][1]["kind"] == "notice"
    assert rows[1]["turn"]["blocks"][2]["name"] == "memory_search"
    assert [event["type"] for event in rows[1]["turn"]["events"]] == [
        "notice", "tool_start", "tool_end",
    ]


def test_phone_chat_history_attaches_saved_prompts_to_the_user_turn(tmp_path, monkeypatch):
    import json
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.runtime import prompt_store

    session_path = tmp_path / "session-with-prompts.jsonl"
    session_path.write_text(json.dumps({
        "id": "user-entry-1", "ts": 100,
        "message": {"role": "user", "content": "hello"},
    }), encoding="utf-8")
    expected = {
        "system_prompt": "Use the connected workspace tools.",
        "system_label": "Effective system prompt",
        "system_note": "Applies to chat mode.",
        "injected_prompt": "Relevant user context.",
    }

    class _Client:
        def sync_shared_chat(self):
            pass

        def active_session_path(self):
            return str(session_path)

    monkeypatch.setattr(mb, "client", _Client())
    monkeypatch.setattr(prompt_store, "load", lambda _sid: {"user-entry-1": expected})

    rows = mb.chat_history("chat")

    assert len(rows) == 1
    assert rows[0]["role"] == "user"
    assert rows[0]["text"] == "hello"
    assert rows[0]["prompt_details"] == expected
    assert rows[0]["history_id"]


def test_improved_project_reload_keeps_native_prompt_details(monkeypatch):
    from freeda_app.runtime import code_backend

    api = _improved_workspace().ImprovedApi
    rows = [{"backend": "opencode", "role": "user", "content": "do the thing"}]
    detail = {"system_prompt": "captured system", "injected_prompt": "captured context"}
    saved = []
    monkeypatch.setattr(code_backend, "set_prompt_details",
                        lambda conv, backend, content, prompt: saved.append(
                            (conv, backend, content, prompt)) or True)

    merged = api._merge_project_prompt_details(
        "conv-1", rows, [{"kind": "user", "text": "do the thing",
                           "prompt_details": detail}])

    assert merged[0]["prompt_details"] == detail
    assert saved == [("conv-1", "opencode", "do the thing", detail)]


def test_improved_chat_restores_failed_prompt_and_its_captured_details(tmp_path, monkeypatch):
    from freeda_app.runtime import prompt_store

    monkeypatch.setattr(prompt_store, "STORE_DIR", tmp_path / "prompts")
    turn_id = str(live_turn.begin("please continue", "desktop", "chat",
                                  session="freeda-chat-session"))
    live_turn.event(turn_id, "reasoning", {"text": "checking current state"})
    live_turn.finish(turn_id, "error", error="APIError: request timed out")
    detail = {"system_prompt": "exact system", "injected_prompt": "exact injected context"}
    prompt_store.append("freeda-chat-session", f"turn:{turn_id}", detail)
    data = {"id": "stable-transcript-id", "name": "freeda-chat-session.jsonl",
            "items": [], "ok": True}

    restored = _improved_workspace().ImprovedApi._restore_failed_chat_activity(data)

    assert restored["id"] == "stable-transcript-id"
    assert restored["items"][0]["kind"] == "user"
    assert restored["items"][0]["text"] == "please continue"
    assert restored["items"][0]["prompt_details"]["system_prompt"] == "exact system"
    assert restored["items"][0]["prompt_details"]["injected_prompt"] == "exact injected context"
    assert any(item.get("kind") == "error" and "timed out" in item.get("message", "")
               for item in restored["items"])


def test_code_history_backfill_marks_unknown_provenance_without_inventing_it(tmp_path, monkeypatch):
    from freeda_app.runtime import code_backend

    monkeypatch.setattr(code_backend, "CONVERSATION_DIR", tmp_path / "conversations")
    code_backend.append_turn("prompt-backfill", "opencode", "user", "legacy request")

    assert code_backend.backfill_prompt_details("prompt-backfill", native_checked=True) == 2
    detail = code_backend.read_turns("prompt-backfill")[0]["prompt_details"]
    assert detail["system_prompt"] == ""
    assert "not saved" in detail["system_note"]
    assert detail["injected_prompt"] == ""
    assert detail["native_recovery_checked"] is True


def test_a_failed_turn_shows_the_failure_not_its_last_narration():
    """The recurring bug: a timed-out turn reopened showing "Now I'll edit...".

    Narration is folded work, never an answer, so a failed turn's row carries
    the error and only its tool/reasoning/failure blocks.
    """
    turn = _begin()
    live_turn.event(turn, "tool_start", {"name": "read", "args": {"path": "workspace.py"}})
    live_turn.event(turn, "text", {"text": "Now I'll edit the file."})
    live_turn.finish(turn, "error", error="APIError: request timed out after 600s")

    rows = live_turn.recover_turns(None, "c-1", [_user()])

    assert "Now I'll edit" not in rows[1]["content"]
    assert "request timed out" in rows[1]["content"]
    assert not [b for b in rows[1]["blocks"] if b.get("type") == "text"]
    assert [b["label"] for b in rows[1]["blocks"]
            if b.get("type") == "event"] == ["Failed"]


def test_a_completed_turn_records_its_final_text_as_the_reply():
    """A finished turn ends with its last text block, not its narration."""
    turn = _begin()
    live_turn.event(turn, "text", {"text": "Let me read it first."})
    live_turn.event(turn, "tool_start", {"name": "read", "args": {"path": "x"}})
    live_turn.event(turn, "tool_end", {"name": "read", "result": "ok"})
    live_turn.event(turn, "text", {"text": "Done - it is fixed."})
    live_turn.finish(turn, "complete")

    snap = live_turn.snapshot(None, "c-1")
    assert snap["status"] == "complete"
    assert snap["reply"] == "Done - it is fixed."

    rows = live_turn.recover_turns(None, "c-1", [_user()])
    assert rows[1]["content"] == "Done - it is fixed."
