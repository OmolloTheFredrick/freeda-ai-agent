"""The OpenCode delegated-report barrier (incident 017, decision 0159/0160).

These drive the real ``agent.stream_opencode`` with a scripted ``opencode``
executable, so the barrier is exercised on the wire shape, not asserted from the
diff. No live backend is called.

Cases:
- root idle while a delegated ``task`` call is still running -> a
  ``delegation_wait`` event, and ``turn_done`` only after the report arrives;
- the stream closing with the delegation outstanding -> an error, never a
  narration-as-final completion;
- an ordinary turn with no delegation -> unchanged (no new events).
"""
from __future__ import annotations

import asyncio
import json
import os
import types
from pathlib import Path

import pytest

from freeda_app.cli import agent
from freeda_app.runtime import live_turn


def _write_fake(tmp_path: Path, *lines: str, code: int = 0) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    body = "\n".join(lines)
    script.write_text(
        "#!/bin/sh\n"
        f"cat <<'OUT'\n{body}\nOUT\n"
        f"exit {code}\n",
        encoding="utf-8")
    script.chmod(0o755)
    return bindir


def _run(monkeypatch, bindir: Path) -> list[tuple[str, object]]:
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


def _tool_line(*, call_id: str, name: str, status: str, output: str = "") -> str:
    part = {"type": "tool", "tool": name, "callID": call_id,
            "state": {"status": status, "input": {"prompt": "investigate"}}}
    if output:
        part["state"]["output"] = output
    return json.dumps({"type": "tool", "part": part})


def test_root_idle_waits_for_a_delegated_report(tmp_path, monkeypatch):
    bindir = _write_fake(
        tmp_path,
        _tool_line(call_id="c1", name="task", status="running"),
        '{"type":"session.idle"}',
        _tool_line(call_id="c1", name="task", status="completed", output="report"),
    )
    events = _run(monkeypatch, bindir)
    kinds = [kind for kind, _ in events]

    assert "delegation_start" in kinds
    assert "delegation_wait" in kinds
    # The turn stays open across the wait and closes only after the tool reports.
    assert kinds.index("delegation_wait") < kinds.index("delegation_end")
    assert kinds.index("delegation_end") < kinds.index("turn_done")
    assert "error" not in kinds
    wait = dict(events)["delegation_wait"]
    assert wait["agents"] == [{"call_id": "c1", "name": "task"}]
    assert "turn_done" not in kinds[:kinds.index("delegation_end")]


def test_a_delegation_that_never_reports_fails_the_turn(tmp_path, monkeypatch):
    bindir = _write_fake(
        tmp_path,
        _tool_line(call_id="c1", name="subagent", status="running"),
        '{"type":"session.idle"}',
    )
    events = _run(monkeypatch, bindir)
    kinds = [kind for kind, _ in events]

    assert "delegation_wait" in kinds
    assert "turn_done" not in kinds
    errors = [payload for kind, payload in events if kind == "error"]
    assert errors and "ended before delegated work reported back" in errors[-1]
    assert "subagent" in errors[-1]


def test_an_ordinary_turn_is_unchanged(tmp_path, monkeypatch):
    bindir = _write_fake(
        tmp_path,
        '{"type":"text","part":{"id":"t1","text":"hello"}}',
        '{"type":"session.idle"}',
    )
    events = _run(monkeypatch, bindir)
    kinds = [kind for kind, _ in events]

    assert "text" in kinds and "turn_done" in kinds
    assert not any(kind.startswith("delegation_") for kind in kinds)


def test_a_non_delegation_tool_does_not_hold_the_turn(tmp_path, monkeypatch):
    bindir = _write_fake(
        tmp_path,
        _tool_line(call_id="c1", name="read", status="running"),
        '{"type":"session.idle"}',
    )
    kinds = [kind for kind, _ in _run(monkeypatch, bindir)]
    assert "turn_done" in kinds
    assert not any(kind.startswith("delegation_") for kind in kinds)


def test_the_wait_phase_label_handles_a_missing_agent_list():
    assert live_turn.phase_for("delegation_wait", {})["label"] == \
        "Waiting for delegated reports"
    assert live_turn.phase_for("delegation_wait", {"agents": [{"name": "a"}]})["label"] == \
        "Waiting for 1 delegated report"
    assert live_turn.phase_for(
        "delegation_wait", {"agents": [{"name": "a"}, {"name": "b"}]})["label"] == \
        "Waiting for 2 delegated reports"