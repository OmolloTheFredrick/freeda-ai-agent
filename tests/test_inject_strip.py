"""Injected context (``[Relevant memory]`` and friends) never becomes the turn.

The client appends the retrieval and working blocks to the user input so the
model sees them. They are data for one turn, not words the owner wrote, so the
code that records, recalls, lists and displays a user turn must strip them.
Otherwise the block is persisted, shown back on the next open, and injected a
second time the following turn.
"""
from __future__ import annotations

from freeda_core import inject

MEMORY_BLOCK = ("[Relevant memory]\n"
                "- (memory m_1, fact) my staging port is 18800")


def test_strip_removes_an_appended_memory_block():
    assert inject.strip(f"what's my port?\n\n{MEMORY_BLOCK}") == "what's my port?"


def test_strip_keeps_a_plain_turn_unchanged():
    assert inject.strip("just my own words") == "just my own words"


def test_strip_removes_every_trailing_block():
    text = ("do the thing\n\n"
            f"{MEMORY_BLOCK}\n\n"
            "[Working memory]\nGoal: ship it")
    assert inject.strip(text) == "do the thing"


def test_request_drops_a_leading_handover():
    text = ("[Handover from previous segment s.jsonl, 2026-11-22]\n"
            "Goal: g\n"
            "Recent tail:\n"
            "User: an older thing\n"
            "\n"
            "the real request\n\n"
            f"{MEMORY_BLOCK}")
    assert inject.request(text) == "the real request"


def test_request_matches_strip_without_a_handover():
    assert inject.request(f"hi\n\n{MEMORY_BLOCK}") == "hi"


def test_a_nested_copy_is_still_stripped():
    # The feedback loop: a block whose lines themselves quote a block.
    nested = ("[Relevant memory]\n"
              "- (memory m_2, fact) "
              "[Relevant memory] - (memory m_1, fact) port 18800")
    assert inject.strip(f"ask\n\n{nested}") == "ask"


def test_code_backend_user_request_strips_a_recorded_block():
    from freeda_app.runtime import code_backend

    assert code_backend.user_request(f"question\n\n{MEMORY_BLOCK}") == "question"


def test_code_backend_log_records_only_the_owner_words(monkeypatch, freeda_home,
                                                       isolated_transcripts):
    from freeda_app.runtime import code_backend

    conv = "c-inject-test"
    code_backend.append_turn(conv, "opencode", "user", f"ship it\n\n{MEMORY_BLOCK}")
    rows = code_backend.read_turns(conv)
    assert [r["content"] for r in rows if r["role"] == "user"] == ["ship it"]


def test_read_turns_masks_a_legacy_polluted_row(freeda_home, isolated_transcripts):
    import json

    from freeda_app.runtime import code_backend

    conv = "c-legacy"
    path = code_backend._log_path(conv)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"role": "user",
                    "content": f"old question\n\n{MEMORY_BLOCK}"}) + "\n",
        encoding="utf-8")
    rows = code_backend.read_turns(conv)
    assert [r["content"] for r in rows] == ["old question"]


def test_segment_turn_keeps_only_the_owner_words():
    from freeda_core import segment

    turn = segment.normalise_turn(
        {"role": "user", "content": f"remember this\n\n{MEMORY_BLOCK}"}, seq=0)
    assert turn["content"] == "remember this"


def test_segment_leaves_an_assistant_turn_alone():
    from freeda_core import segment

    # Only the owner's turn can carry the injected blocks; an assistant reply
    # that happens to quote the heading must not be rewritten.
    body = "Here is what I recalled:\n[Relevant memory]\n- x"
    turn = segment.normalise_turn({"role": "assistant", "content": body}, seq=1)
    assert turn["content"] == body
