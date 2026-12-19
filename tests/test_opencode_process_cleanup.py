"""An OpenCode turn must stop the whole process tree, not just the CLI child.

``opencode`` spawns shell/tool children. The adapter used to kill only the direct
CLI process, so a descendant could keep working (writing files, moving windows)
after the UI had closed the turn and released the folder lock (incident 009,
``docs/INCIDENTS.md``). These tests drive the real ``stream_opencode`` with a
scripted ``opencode`` that leaves a delayed child behind, and check the child is
stopped on normal completion and on a Stop, and that the adapter closes the
stream (running its cleanup) before it releases the folder lock.
"""
from __future__ import annotations

import asyncio
import os
import time
import types
from pathlib import Path

import pytest

from freeda_app.cli import agent
from freeda_app.runtime import code_backend
from freeda_app.runtime import local_qwen_client as lqc
from freeda_core import coding_agents


def _provider(name: str = "opencode", model: str = "test/model"):
    return types.SimpleNamespace(name=name, model=model, api_key="",
                                 base_url="opencode" if name == "opencode" else "")


def _use_fake_opencode(monkeypatch, bindir: Path) -> None:
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(agent, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(agent, "OPENCODE_AUTO", True)


def _sentinel_script(tmp_path: Path, *, delay: float, tail: str = "exit 0\n") -> Path:
    """A fake ``opencode`` that leaves a child which writes a sentinel late.

    The child inherits the run's process group, so a whole-tree stop kills it.
    If only the direct CLI process were killed the child would outlive the turn
    and write ``$SENTINEL`` after ``delay`` seconds.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    script.write_text(
        "#!/bin/sh\n"
        f"( sleep {delay}; touch \"$SENTINEL\" ) &\n"
        + tail,
        encoding="utf-8")
    script.chmod(0o755)
    return bindir


def _collect(monkeypatch, bindir: Path, prompt: str = "hi") -> list[tuple[str, str]]:
    model = types.SimpleNamespace(model_id="opencode/test", base_url="opencode")
    events: list[tuple[str, str]] = []

    async def collect() -> None:
        async for kind, payload in agent.stream_opencode(prompt, model, cont=False):
            events.append((kind, payload))

    asyncio.run(collect())
    return events


def test_turn_end_stops_the_whole_process_tree(tmp_path, monkeypatch):
    sentinel = tmp_path / "leaked.txt"
    monkeypatch.setenv("SENTINEL", str(sentinel))
    # A wide margin: the descendant writes at 2 s, so even a slow CI/pytest host
    # has time to run the turn's teardown before a missed kill could look like a
    # pass. A genuinely missed kill still writes the sentinel.
    bindir = _sentinel_script(
        tmp_path, delay=2.0,
        tail="printf '%s\\n' '{\"type\":\"session.idle\"}'\nexit 0\n")
    _use_fake_opencode(monkeypatch, bindir)

    events = _collect(monkeypatch, bindir)
    assert [k for k, _ in events].count("turn_done") == 1

    # Give the child long past its write time; a missed kill would leave the file.
    time.sleep(2.5)
    assert not sentinel.exists(), "a tool descendant outlived the finished turn"


def test_stop_kills_the_whole_process_tree(tmp_path, monkeypatch):
    sentinel = tmp_path / "leaked.txt"
    monkeypatch.setenv("SENTINEL", str(sentinel))
    # The parent stays alive so the Stop, not a natural exit, ends the turn.
    bindir = _sentinel_script(
        tmp_path, delay=0.6,
        tail="printf '%s\\n' '{\"type\":\"text\",\"part\":"
             "{\"id\":\"p1\",\"text\":\"working\"}}'\nsleep 5\n")
    _use_fake_opencode(monkeypatch, bindir)
    model = types.SimpleNamespace(model_id="opencode/test", base_url="opencode")

    async def drive() -> None:
        first = asyncio.Event()

        async def consume() -> None:
            async for kind, _ in agent.stream_opencode("hi", model, cont=False):
                if kind == "text":
                    first.set()

        task = asyncio.ensure_future(consume())
        await asyncio.wait_for(first.wait(), 5)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(drive())

    time.sleep(1.0)
    assert not sentinel.exists(), "a tool descendant outlived a stopped turn"


def test_adapter_closes_the_stream_when_the_turn_ends(tmp_path, monkeypatch,
                                                      freeda_home,
                                                      isolated_transcripts):
    """The backend's cleanup must run before the folder lock is released."""
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: str(project))

    client = lqc.LocalLMClient()
    fa = lqc._agent()
    closed = {"ran": False}

    async def scripted(prompt, model, cont, cwd=None, session=None,
                       principal="", tier=""):
        try:
            yield "session", "ses_one"
            yield "text", "the answer"
            yield "turn_done", {}
        finally:
            # ``stream_opencode``'s real finally stops the process tree here.
            closed["ran"] = True

    monkeypatch.setattr(fa, "stream_opencode", scripted)
    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": "do the thing"}],
        use_tools=True, provider=_provider(), host=client)

    async def drive() -> None:
        await adapter.run(task)
        # Checked before the loop closes, so a lazily garbage-collected generator
        # would still read as open here.
        assert closed["ran"] is True

    asyncio.run(drive())
