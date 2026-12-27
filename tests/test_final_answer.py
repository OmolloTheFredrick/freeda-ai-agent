"""A finished turn shows only the final response, not the narration before it.

OpenCode streams narration text between tool calls. Every text block used to be
concatenated into the answer, so a finished turn replayed "Let me check..." and
"Now I'll edit..." above the real reply. The answer is the last text block; the
whole stream stays in ``blocks`` for the fold. History rebuilds the same fold
and its metadata from the canonical log row.
"""
from __future__ import annotations

from freeda_app.bridges import mobile_bridge
from freeda_app.runtime.local_qwen_client import _final_answer


def test_answer_is_the_last_text_block_not_the_narration():
    blocks = [
        {"type": "reasoning", "text": "thinking out loud"},
        {"type": "text", "text": "Let me read the file first."},
        {"type": "tool", "name": "read", "result": "ok"},
        {"type": "text", "text": "Done - the fix is in place."},
    ]
    parts = ["Let me read the file first.", "Done - the fix is in place."]
    assert _final_answer(blocks, parts) == "Done - the fix is in place."


def test_answer_falls_back_to_every_part_when_there_are_no_text_blocks():
    assert _final_answer([{"type": "reasoning", "text": "hmm"}], ["a", "b"]) == "ab"


def test_history_turn_rebuilds_the_fold_from_the_log_row():
    row = {
        "role": "assistant", "content": "Done.",
        "blocks": [
            {"type": "tool", "name": "exec", "result": "exit 0"},
            {"type": "text", "text": "Done."},
        ],
        "tools": ["exec"], "model": "opencode/big", "ts": 1700000000.0,
        "backend": "opencode", "reasoning": "why",
    }
    turn = mobile_bridge._history_turn(row, "code")
    assert turn["mode"] == "code"
    assert turn["model"] == "opencode/big"
    assert turn["ts"] == 1700000000.0
    assert turn["tools"] == ["exec"]
    assert turn["reasoning"] == "why"
    assert [e["type"] for e in turn["events"]] == ["tool_start", "tool_end"]
    assert turn["events"][0]["data"]["name"] == "exec"


def test_history_turn_renders_even_without_metadata():
    """An older row still gets a fold line, so every turn shows Done · N events."""
    turn = mobile_bridge._history_turn({"role": "assistant", "content": "hi"}, "code")
    assert turn["mode"] == "code"
    assert "events" not in turn


# ---------------------------------------------------------------------------
# Narration retention: drop a trailing text block only when it IS the answer
# (docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md, decision 0136)
# ---------------------------------------------------------------------------
def test_history_turn_keeps_a_trailing_narration_part():
    row = {
        "role": "assistant", "content": "Done.",
        "blocks": [
            {"type": "tool", "name": "exec", "result": "exit 0"},
            {"type": "text", "text": "Now I'll check the result."},  # narration
        ],
    }
    turn = mobile_bridge._history_turn(row, "code")
    assert [b["kind"] for b in turn["blocks"]] == ["tool", "text"]
    assert turn["blocks"][-1]["text"] == "Now I'll check the result."


def test_history_turn_drops_the_trailing_block_only_when_it_is_the_answer():
    row = {
        "role": "assistant", "content": "Done.",
        "blocks": [
            {"type": "tool", "name": "exec", "result": "exit 0"},
            {"type": "text", "text": "Done."},  # the answer itself
        ],
    }
    turn = mobile_bridge._history_turn(row, "code")
    assert [b["kind"] for b in turn["blocks"]] == ["tool"]


def test_merge_journal_keeps_trailing_narration_when_the_reply_is_separate():
    turn = {"mode": "chat"}
    snapshot = {
        "status": "complete", "reply": "All done.",
        "blocks": [
            {"kind": "tool", "name": "read"},
            {"kind": "text", "text": "Let me check that."},
        ],
    }
    out = mobile_bridge._merge_journal_turn(turn, snapshot)
    assert [b["kind"] for b in out["blocks"]] == ["tool", "text"]


def test_merge_journal_drops_the_answer_block_when_it_matches_the_reply():
    turn = {"mode": "chat"}
    snapshot = {
        "status": "complete", "reply": "All done.",
        "blocks": [
            {"kind": "tool", "name": "read"},
            {"kind": "text", "text": "All done."},
        ],
    }
    out = mobile_bridge._merge_journal_turn(turn, snapshot)
    assert [b["kind"] for b in out["blocks"]] == ["tool"]


def test_merge_journal_preserves_durable_recovery_identity_and_state():
    recovery = {
        "schema": 1, "category": "unknown", "cleanup": "unknown",
        "actions": [{"id": "check_status", "label": "Refresh status"}],
    }
    out = mobile_bridge._merge_journal_turn({"mode": "code"}, {
        "id": "turn-durable-123", "session": "conversation-1",
        "mode": "code", "status": "error", "error": "request timed out",
        "recovery": recovery,
    })
    assert out["id"] == "turn-durable-123"
    assert out["session"] == "conversation-1"
    assert out["recovery"] == recovery
