"""Hydration keeps the canonical turn's order and its reply last.

A backend can split one turn into several native messages: a 600 s timeout is
followed by an auto-continue, so the native row that best matches the turn is
the *continuation* segment, not the whole turn. Prepending that row's blocks put
the reply into the fold body and left the continuation's last narration line as
the visible answer (incident 012, decision 0112).
"""
from __future__ import annotations

def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def tool_block(call_id: str, name: str) -> dict:
    return {"type": "tool", "id": call_id, "name": name, "args": {}, "result": ""}


def _api():
    from freeda_app.surfaces import workspace

    return workspace.WorkspaceApi()


# -- the merge itself -------------------------------------------------------


def test_a_continuation_segment_never_buries_the_reply():
    api = _api()
    canonical = [
        text_block("I'll take on C5b. First, the route check."),
        tool_block("t1", "shell"),
        text_block("Committed. Now restarting the bridge."),
        text_block("C5b is done, committed, and both processes are reloading."),
    ]
    continuation = [
        text_block("Committed. Now restarting the bridge."),
        tool_block("t2", "shell"),
        text_block("C5b is done, committed, and both processes are reloading."),
    ]

    merged = api._merge_native_blocks(canonical, continuation)

    assert [b.get("text") for b in merged if b["type"] == "text"][-1] == \
        "C5b is done, committed, and both processes are reloading."
    # The detail the canonical log lacks is kept, after the block it followed.
    assert [b.get("name") for b in merged if b["type"] == "tool"] == ["shell", "shell"]
    assert merged[-1]["text"].startswith("C5b is done")


def test_the_canonical_order_is_preserved():
    api = _api()
    canonical = [
        text_block("first"),
        tool_block("t1", "read"),
        text_block("reply"),
    ]
    continuation = [
        text_block("first"),
        tool_block("t9", "write"),
        text_block("reply"),
    ]

    merged = api._merge_native_blocks(canonical, continuation)

    assert [b["type"] for b in merged] == ["text", "tool", "tool", "text"]
    assert merged[0]["text"] == "first"
    assert merged[-1]["text"] == "reply"


def test_detail_before_the_first_anchor_is_kept_at_the_start():
    api = _api()
    merged = api._merge_native_blocks(
        [text_block("reply")],
        [{"type": "reasoning", "text": "checking"}, text_block("reply")],
    )

    assert [b["type"] for b in merged] == ["reasoning", "text"]
    assert merged[-1]["text"] == "reply"


def test_native_only_detail_after_the_last_text_stays_above_the_answer():
    api = _api()
    merged = api._merge_native_blocks(
        [text_block("reply")],
        [text_block("reply"), tool_block("t1", "shell")],
    )

    assert [b["type"] for b in merged] == ["tool", "text"]
    assert merged[-1]["text"] == "reply"


def test_merging_twice_adds_nothing():
    api = _api()
    canonical = [text_block("first"), text_block("reply")]
    native = [text_block("first"), tool_block("t1", "shell"), text_block("reply")]

    once = api._merge_native_blocks(canonical, native)
    twice = api._merge_native_blocks(once, native)

    assert [b for b in once] == [b for b in twice]


# -- through the page -------------------------------------------------------


def test_the_page_shows_the_reply_as_the_turns_last_bubble(monkeypatch, freeda_home):
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    api = workspace.WorkspaceApi()
    reply = "C5b is done, committed, and both processes are reloading. Report below."
    rows = [
        {"role": "user", "content": "Take on C5b'", "ts": 1.0},
        {"role": "assistant", "backend": "opencode", "content": reply, "ts": 2.0,
         "blocks": [
             text_block("I'll take on C5b. First, the route check."),
             tool_block("t1", "shell"),
             text_block("Committed. Now restarting the bridge."),
             text_block(reply),
         ]},
    ]
    native = [{
        "text": "Committed. Now restarting the bridge. " + reply,
        "blocks": [
            text_block("Committed. Now restarting the bridge."),
            tool_block("t2", "shell"),
            text_block(reply),
        ],
    }]
    monkeypatch.setattr(api, "_native_history_rows", lambda conv, backend: native)

    page = api._conversation_page(rows, conversation="c-test")
    assistant = [item["text"] for item in page["items"] if item.get("kind") == "assistant"]

    assert assistant[-1].startswith("C5b is done")
    assert assistant.index("Committed. Now restarting the bridge.") < len(assistant) - 1
