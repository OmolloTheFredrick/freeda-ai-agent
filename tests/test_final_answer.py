"""A finished turn shows only the final response, not the narration before it.

OpenCode streams narration text between tool calls. Every text block used to be
concatenated into the answer, so a finished turn replayed "Let me check..." and
"Now I'll edit..." above the real reply. The answer is the last text block; the
whole stream stays in ``blocks`` for the fold. History rebuilds the same fold
and its metadata from the canonical log row.
"""
from __future__ import annotations

import mobile_bridge
from local_qwen_client import _final_answer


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
