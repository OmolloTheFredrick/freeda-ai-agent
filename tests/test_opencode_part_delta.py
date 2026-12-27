"""An OpenCode part's cumulative text is streamed as deltas.

``opencode run --format json`` re-sends a text/reasoning part's whole text on
every event. Every consumer -- the phone's ``mergeLiveText``, the server's
``live_turn`` journal, the answer blocks -- appends each payload, so a
cumulative payload doubles the narration and glued the parts together while a
turn ran. ``stream_opencode`` now emits only each part's new suffix.
"""
from __future__ import annotations

import asyncio
import os
import types
from pathlib import Path

from freeda_app.cli import agent


def _write_fake(tmp_path: Path, stdout: str) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    script.write_text(
        "#!/bin/sh\n"
        f"cat <<'OUT'\n{stdout}\nOUT\n"
        "exit 0\n",
        encoding="utf-8")
    script.chmod(0o755)
    return bindir


def _collect(monkeypatch, bindir: Path) -> list[tuple[str, object]]:
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(agent, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(agent, "OPENCODE_AUTO", True)
    model = types.SimpleNamespace(model_id="opencode/test", base_url="opencode")
    events: list[tuple[str, object]] = []

    async def collect() -> None:
        async for kind, payload in agent.stream_opencode("hi", model, cont=False):
            events.append((kind, payload))

    asyncio.run(collect())
    return events


def test_part_delta_returns_only_the_new_suffix():
    seen: dict[str, str] = {}
    assert agent._part_delta(seen, "p1", "Hello") == "Hello"
    assert agent._part_delta(seen, "p1", "Hello world") == " world"
    # A re-send that adds nothing yields nothing.
    assert agent._part_delta(seen, "p1", "Hello world") == ""
    # A fresh part starts from scratch.
    assert agent._part_delta(seen, "p2", "Second") == "Second"


def test_cumulative_part_text_becomes_deltas(tmp_path, monkeypatch):
    stdout = "\n".join([
        '{"type":"text","part":{"id":"p1","type":"text","text":"Hello"}}',
        '{"type":"text","part":{"id":"p1","type":"text","text":"Hello world"}}',
        '{"type":"text","part":{"id":"p2","type":"text","text":"Second part"}}',
        '{"type":"reasoning","part":{"id":"r1","text":"Think"}}',
        '{"type":"reasoning","part":{"id":"r1","text":"Thinking"}}',
    ])
    events = _collect(monkeypatch, _write_fake(tmp_path, stdout))
    texts = [payload for kind, payload in events if kind == "text"]
    reasons = [payload["text"] for kind, payload in events if kind == "reasoning"]
    assert texts == ["Hello", " world", "Second part"]
    assert reasons == ["Think", "ing"]
    # The fold re-concatenates the deltas without doubling.
    assert "".join(texts) == "Hello worldSecond part"


def test_true_deltas_pass_through(tmp_path, monkeypatch):
    stdout = "\n".join([
        '{"type":"text","delta":"one "}',
        '{"type":"text_delta","text":"two"}',
        '{"type":"reasoning_delta","text":"why"}',
    ])
    events = _collect(monkeypatch, _write_fake(tmp_path, stdout))
    assert [p for k, p in events if k == "text"] == ["one ", "two"]
    assert [p["text"] for k, p in events if k == "reasoning"] == ["why"]


def test_child_session_update_detects_the_markers():
    assert agent._child_session_update(
        {"_meta": {"opencode/child-session": {"id": "c"}}}) is True
    assert agent._child_session_update({"parentID": "p"}) is True
    assert agent._child_session_update({"parent_id": "p"}) is True
    assert agent._child_session_update(
        {"part": {"_meta": {"opencode/child-session": {"id": "c"}}}}) is True
    # A plain root event is not a child.
    assert agent._child_session_update({"sessionID": "root"}) is False


def test_only_the_first_session_id_is_reported(tmp_path, monkeypatch):
    """The run's own session wins; a later child id never becomes the session.

    ``opencode run`` reports every line under the prompt's session, but a build
    that forwards child updates tags them ``opencode/child-session`` and carries
    the child's id. Only the first (root) id may reach the conversation.
    """
    stdout = "\n".join([
        '{"type":"step_start","sessionID":"ses_root","part":{"id":"s1"}}',
        '{"type":"text","sessionID":"ses_root","part":{"id":"t1","text":"hi"}}',
        '{"type":"text","sessionID":"ses_child",'
        '"part":{"id":"t2","text":"child","_meta":{"opencode/child-session":{"id":"ses_child"}}}}',
        '{"type":"text","sessionID":"ses_child","part":{"id":"t3","text":"child again"}}',
    ])
    events = _collect(monkeypatch, _write_fake(tmp_path, stdout))
    assert [p for k, p in events if k == "session"] == ["ses_root"]


# --------------------------------------------------------------------------- #
# Final-step detection (incident 004)
# --------------------------------------------------------------------------- #
def test_final_step_helpers():
    assert agent._final_step("step_finish", {"reason": "stop"}, {}) is True
    assert agent._final_step("step_finish", {"reason": "tool-calls"}, {}) is False
    assert agent._final_step("step_finish", {"reason": "tool_calls"}, {}) is False
    assert agent._final_step("step_finish", {"reason": "unknown"}, {}) is False
    # The reason may sit on the event, or be an object.
    assert agent._final_step("step_finish", {}, {"finish": "stop"}) is True
    assert agent._final_step("step_finish", {}, {"reason": {"normalized": "stop"}}) is True
    assert agent._final_step("session.step.ended", {}, {"finish": "tool-calls"}) is False
    # Session-idle markers end the turn.
    assert agent._final_step("session.idle", {}, {}) is True
    assert agent._final_step("idle", {}, {}) is True
    assert agent._final_step("session.execution.succeeded", {}, {}) is True
    # A per-step message completion is not a turn-end signal.
    assert agent._final_step("message.completed", {}, {}) is False
    # A plain text part is never terminal.
    assert agent._final_step("text", {}, {}) is False
    assert agent._step_reason({"reason": "Stop"}, {}) == "stop"


def test_final_step_ends_the_run_early(tmp_path, monkeypatch):
    """``step-finish`` (reason stop) closes the turn; later lines are ignored.

    Incident 004: OpenCode reports its final step done, but a lingering tool
    child can hold stdout open, so the turn used to stay busy until the idle
    watchdog or the overall cap. The line after the final step must not be read.
    """
    stdout = "\n".join([
        '{"type":"text","sessionID":"s","part":{"id":"t1","text":"answer"}}',
        '{"type":"step-finish","sessionID":"s","part":{"id":"s1","reason":"stop"}}',
        '{"type":"text","sessionID":"s","part":{"id":"t2","text":"TOO LATE"}}',
    ])
    events = _collect(monkeypatch, _write_fake(tmp_path, stdout))
    assert [p for k, p in events if k == "text"] == ["answer"]
    assert [k for k, _ in events].count("turn_done") == 1


def test_tool_call_step_finish_does_not_end_the_run(tmp_path, monkeypatch):
    """A step that stopped to call a tool is not the final step."""
    stdout = "\n".join([
        '{"type":"step-finish","sessionID":"s","part":{"id":"s1","reason":"tool-calls"}}',
        '{"type":"text","sessionID":"s","part":{"id":"t1","text":"after tools"}}',
        '{"type":"step-finish","sessionID":"s","part":{"id":"s2","reason":"stop"}}',
    ])
    events = _collect(monkeypatch, _write_fake(tmp_path, stdout))
    assert [p for k, p in events if k == "text"] == ["after tools"]
    assert [k for k, _ in events].count("turn_done") == 1


def test_session_idle_markers_end_the_run(tmp_path, monkeypatch):
    for marker in ('{"type":"session.idle","sessionID":"s"}',
                   '{"type":"idle","sessionID":"s"}',
                   '{"type":"session.execution.succeeded","sessionID":"s"}',
                   '{"type":"session.step.ended","sessionID":"s","finish":"stop"}'):
        events = _collect(monkeypatch, _write_fake(tmp_path, marker))
        assert "turn_done" in [k for k, _ in events], marker

