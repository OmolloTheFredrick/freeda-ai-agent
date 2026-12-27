"""The post-delegation synthesis never falls back to the pre-report narration.

Incident 017 / decision 0159 keeps the OpenCode turn open for a delegated report
and then resumes the same session to synthesize. Decision 0160 found the resumed
attempt could fall back to the narration that preceded the reports when the
synthesis produced no text. These tests drive the real adapter with a scripted
``opencode`` (no live backend).
"""
from __future__ import annotations

import asyncio
import os
import types
from pathlib import Path

import pytest

from freeda_app.runtime import code_backend
from freeda_app.runtime import local_qwen_client as lqc
from freeda_core import coding_agents


def _provider(name: str = "opencode", model: str = "test/model"):
    return types.SimpleNamespace(name=name, model=model, api_key="",
                                 base_url="opencode" if name == "opencode" else "")


NARRATION = "let me check the related work"
DELEGATION_LINES = (
    '{"type":"session","sessionID":"ses_1"}',
    '{"type":"text","part":{"id":"t1","text":"' + NARRATION + '"}}',
    '{"type":"tool","part":{"type":"tool","tool":"task","callID":"c1",'
    '"state":{"status":"running"}}}',
    '{"type":"session.idle"}',
    '{"type":"tool","part":{"type":"tool","tool":"task","callID":"c1",'
    '"state":{"status":"completed","output":"report"}}}',
)


def _write_fake(tmp_path: Path, *, synthesis_lines: tuple[str, ...]) -> Path:
    """OpenCode that delegates on the first call and answers the resume call."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    first = "".join(f"printf '%s\\n' '{line}'\n" for line in DELEGATION_LINES)
    resume = "".join(f"printf '%s\\n' '{line}'\n" for line in synthesis_lines)
    script.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        "  *--session*)\n"
        "    " + (resume or ":") + "\n"
        "    ;;\n"
        "  *)\n"
        "    " + first +
        "    ;;\n"
        "esac\n"
        "exit 0\n",
        encoding="utf-8")
    script.chmod(0o755)
    return bindir


def _drive(tmp_path, monkeypatch, *, synthesis_lines):
    project = tmp_path / "project"
    project.mkdir()
    bindir = _write_fake(tmp_path, synthesis_lines=synthesis_lines)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    fa = lqc._agent()
    monkeypatch.setattr(fa, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(fa, "OPENCODE_AUTO", True)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: str(project))
    monkeypatch.setattr(code_backend, "native_session_bytes", lambda *a: -1)

    client = lqc.LocalLMClient()
    adapter = coding_agents.adapter_for("opencode", client)
    seen: list[tuple[str, dict]] = []
    task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": "investigate two things"}],
        use_tools=True, provider=_provider(), host=client,
        on_event=lambda k, p: seen.append((k, p)))
    return adapter, task, seen


def test_the_answer_is_the_synthesis_not_the_narration(tmp_path, monkeypatch,
                                                       freeda_home, isolated_transcripts):
    adapter, task, seen = _drive(
        tmp_path, monkeypatch,
        synthesis_lines=('{"type":"session","sessionID":"ses_1"}',
                         '{"type":"text","part":{"id":"t2","text":"synthesized answer"}}'))

    result = asyncio.run(adapter.run(task))
    content = result.payload["choices"][0]["message"]["content"]

    assert content == "synthesized answer"
    assert NARRATION not in content
    # The wait was announced, and the resume was not a user-visible error.
    kinds = [kind for kind, _ in seen]
    assert "delegation_wait" in kinds
    assert not [p for k, p in seen if k == "error"]


def test_a_synthesis_with_no_text_is_an_error_not_the_narration(
        tmp_path, monkeypatch, freeda_home, isolated_transcripts):
    adapter, task, _seen = _drive(
        tmp_path, monkeypatch,
        synthesis_lines=('{"type":"session","sessionID":"ses_1"}',))

    with pytest.raises(lqc.LocalBackendError, match="produced no synthesis"):
        asyncio.run(adapter.run(task))