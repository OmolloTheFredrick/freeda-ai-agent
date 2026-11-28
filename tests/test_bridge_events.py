"""The wire shape of a phone turn's events: tool detail kept, but bounded."""
from __future__ import annotations

import mobile_bridge


def test_tool_start_keeps_its_arguments():
    frame = mobile_bridge._wire_event(
        "tool_start", {"name": "shell", "args": {"cmd": "ls -la"}})
    assert frame == {"name": "shell", "args": {"cmd": "ls -la"}}


def test_a_large_tool_result_is_capped():
    frame = mobile_bridge._wire_event(
        "tool_end", {"name": "read", "result": "x" * 5000, "error": False})
    assert len(frame["result"]) == 2001
    assert frame["result"].endswith("…")
    assert frame["error"] is False


def test_a_tool_result_is_passed_through_when_small():
    frame = mobile_bridge._wire_event(
        "tool_end", {"name": "read", "result": "ok", "error": True})
    assert frame == {"name": "read", "result": "ok", "error": True}


def test_stream_events_pass_through_unchanged():
    payload = {"text": "hello"}
    assert mobile_bridge._wire_event("text", payload) is payload
