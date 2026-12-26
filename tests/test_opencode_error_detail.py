"""A failed OpenCode run reports its real cause, not the version warning.

``opencode run`` exits nonzero when the model call fails but writes only a
"Server ... has version ...; this client is ... Continuing anyway." warning to
stderr — the provider's own error arrives as a JSON event on stdout. Reading
the stderr tail as the failure made a throttled free model look like a version
mismatch, and hid the ``AI.Error.RateLimit`` that the code brain rotates on.
"""
from __future__ import annotations

import asyncio
import os
import types
from pathlib import Path

import pytest

from freeda_app.cli import agent

VERSION_WARNING = ("Warning: Server at http://127.0.0.1:50279 has version 2.3.0; "
                   "this client is 2.3.2. Continuing anyway.")


def _write_fake(tmp_path: Path, *, stdout: str = "", stderr: str = "",
                code: int = 0) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    script.write_text(
        "#!/bin/sh\n"
        f"cat <<'ERR' 1>&2\n{stderr}\nERR\n"
        f"cat <<'OUT'\n{stdout}\nOUT\n"
        f"exit {code}\n",
        encoding="utf-8")
    script.chmod(0o755)
    return bindir


def _run(monkeypatch, bindir: Path) -> list[tuple[str, str]]:
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(agent, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(agent, "OPENCODE_AUTO", True)
    model = types.SimpleNamespace(model_id="opencode/test", base_url="opencode")
    events: list[tuple[str, str]] = []

    async def collect() -> None:
        async for kind, payload in agent.stream_opencode("hi", model, cont=False):
            events.append((kind, payload))

    asyncio.run(collect())
    return events


def test_stderr_detail_drops_the_version_warning():
    assert agent.opencode_stderr_detail(VERSION_WARNING) == ""
    assert agent.opencode_stderr_detail(VERSION_WARNING + "\nboom") == "boom"


def test_warn_only_stderr_does_not_mask_the_provider_error(tmp_path, monkeypatch):
    bindir = _write_fake(
        tmp_path,
        stdout='{"type":"error","error":{"type":"provider",'
               '"message":"AI.Error.RateLimit: Provider returned error"}}',
        stderr=VERSION_WARNING,
        code=1)
    events = _run(monkeypatch, bindir)
    errors = [payload for kind, payload in events if kind == "error"]
    assert errors, "the run should report an error"
    assert "AI.Error.RateLimit" in errors[-1]
    assert all("Continuing anyway" not in text for text in errors)


def test_a_real_stderr_line_is_still_the_failure(tmp_path, monkeypatch):
    bindir = _write_fake(tmp_path, stdout="",
                         stderr=VERSION_WARNING + "\nError: session not found",
                         code=1)
    events = _run(monkeypatch, bindir)
    assert [p for k, p in events if k == "error"] == [
        "opencode failed: Error: session not found"]


def test_warn_only_stderr_without_a_provider_error_is_a_local_failure(
        tmp_path, monkeypatch):
    bindir = _write_fake(tmp_path, stdout="", stderr=VERSION_WARNING, code=1)
    with pytest.raises(agent.OpenCodeProcessError):
        _run(monkeypatch, bindir)
