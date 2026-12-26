"""The wire shape of a phone turn's events: tool detail kept, but bounded."""
from __future__ import annotations

from freeda_app.bridges import mobile_bridge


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


def test_prompt_details_are_forwardable_without_changing_the_payload():
    payload = {"system_prompt": "system", "system_label": "Effective prompt",
               "system_note": "note", "injected_prompt": "context"}
    assert "prompt_details" in mobile_bridge.FORWARDED_EVENTS
    assert mobile_bridge._wire_event("prompt_details", payload) is payload


def test_run_turn_emits_one_status_per_phase(tmp_path, monkeypatch):
    """A phone turn's status frames name each step, deduped per phase."""
    import asyncio

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))

    class FakeClient:
        def chat(self, messages, **kwargs):
            on_event = kwargs["on_event"]
            on_event("prompt_details", {"system_prompt": "system", "injected_prompt": "context"})
            on_event("state", {"name": "thinking"})
            on_event("reasoning", {"text": "one"})
            on_event("reasoning", {"text": "two"})
            on_event("tool_start", {"name": "shell", "args": {"cmd": "ls -la"}})
            on_event("tool_end", {"name": "shell", "result": "ok"})
            on_event("text", {"text": "done"})
            return {"choices": [{"message": {"content": "done"}}], "route": "fake"}

    monkeypatch.setattr(mobile_bridge, "_client_for", lambda principal: FakeClient())
    frames: list[tuple[str, dict]] = []

    result = asyncio.run(mobile_bridge.run_turn(
        "hi", "chat", emit=lambda kind, payload: frames.append((kind, payload)),
        write=lambda mode: mode))

    assert result["reply"] == "done"
    prompt = next(payload for kind, payload in frames if kind == "prompt_details")
    assert prompt == {"system_prompt": "system", "injected_prompt": "context"}
    phases = [payload["phase"] for kind, payload in frames if kind == "status"]
    assert phases == ["thinking", "routing", "thinking", "reasoning", "tool",
                      "responding", "complete"]
    # The bar names the process only; args and results stay in the tool rows.
    assert all("detail" not in payload for kind, payload in frames if kind == "status")
    tool = next(payload for kind, payload in frames if kind == "tool_start")
    assert tool == {"name": "shell", "args": {"cmd": "ls -la"}}
