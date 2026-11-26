"""A code session the provider rejects as too large recovers in a fresh one.

TokenHarbor's free tier caps a single request at 4 MB. A saved OpenCode session
that outgrows the cap can never be replayed -- every code turn resends the whole
history -- so the OpenCode adapter must treat the rejection like a vanished
session: retry once in a fresh session seeded with the compact hand-over.

These tests drive the real adapter through a scripted ``opencode`` that fails on
the stored ``--session`` and succeeds on a fresh one, the same fake-executable
pattern as ``test_opencode_error_detail.py``.
"""
from __future__ import annotations

import asyncio
import os
import types
from pathlib import Path

import pytest

import agent
import code_backend
import local_qwen_client as lqc
from freeda_core import coding_agents

TOO_LARGE = ("This request is larger than 4 MB, the most a free account can "
             "send. This counts the entire conversation history, tools, and "
             "base64-encoded attachments together.")


def _provider(name: str = "opencode", model: str = "test/model"):
    return types.SimpleNamespace(name=name, model=model, api_key="",
                                 base_url="opencode" if name == "opencode" else "")


def _write_fake(tmp_path: Path, *, error_on_session: str) -> Path:
    """A fake ``opencode`` that fails on ``--session`` and answers otherwise.

    ``error_on_session`` is the body of the failure; a line starting with
    ``"stderr:"`` goes to stderr with a nonzero exit (the "opencode failed"
    path), anything else is emitted as a JSON error event on stdout with exit 0
    (the "opencode error" path).
    """
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    text = str(error_on_session)
    if text.startswith("stderr:"):
        fail = ("printf '%s\\n' '" + text[len("stderr:"):] + "' 1>&2\nexit 1\n")
    else:
        fail = ('printf \'%s\\n\' \'{"type":"error","error":{"type":"provider",'
                '"message":"' + text + '"}}\'\nexit 0\n')
    script.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        "  *--session*)\n"
        "    " + fail +
        "    ;;\n"
        "  *)\n"
        "    printf '%s\\n' '{\"type\":\"session\",\"sessionID\":\"ses_fresh\"}'\n"
        "    printf '%s\\n' '{\"type\":\"text\",\"part\":{\"id\":\"t1\","
        "\"text\":\"recovered\"}}'\n"
        "    exit 0\n"
        "    ;;\n"
        "esac\n",
        encoding="utf-8")
    script.chmod(0o755)
    return bindir


def _use_fake_opencode(monkeypatch, bindir: Path) -> None:
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    fa = lqc._agent()
    monkeypatch.setattr(fa, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(fa, "OPENCODE_AUTO", True)


@pytest.mark.parametrize("failure", [
    "AI.Error.InvalidRequest: " + TOO_LARGE,          # JSON error event, exit 0
    "stderr:Error: " + TOO_LARGE,                      # stderr detail, exit 1
])
def test_too_large_session_retries_fresh(tmp_path, monkeypatch, freeda_home,
                                         isolated_transcripts, failure):
    project = tmp_path / "project"
    project.mkdir()
    bindir = _write_fake(tmp_path, error_on_session=failure)
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: str(project))
    # Keep the size pre-check off the real OpenCode store; this test is about
    # the 413 recovery, and the session is unknown to that store anyway.
    monkeypatch.setattr(code_backend, "native_session_bytes", lambda *a: -1)

    client = lqc.LocalLMClient()
    conv = client._code_conversation()
    # Pin the conversation to a saved session that the provider will reject.
    code_backend.link_session(conv, "opencode", "ses_big", str(project))
    assert code_backend.session_for(conv, "opencode", str(project)) == "ses_big"

    adapter = coding_agents.adapter_for("opencode", client)
    seen: list[tuple[str, dict]] = []
    task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": "do the thing"}],
        use_tools=True, provider=_provider(), host=client,
        on_event=lambda k, p: seen.append((k, p)))

    result = asyncio.run(adapter.run(task))

    # The fresh session's answer is the turn's answer...
    assert result.payload["choices"][0]["message"]["content"] == "recovered"
    assert result.payload["id"] == "ses_fresh"
    # ...and the conversation now points at it, so the next turn does not walk
    # back into the oversized session.
    assert code_backend.session_for(conv, "opencode", str(project)) == "ses_fresh"

    notices = [p for k, p in seen if k == "notice"]
    assert any("too large" in str(n.get("label", "")).lower() for n in notices), \
        f"expected a too-large notice, saw {notices!r}"
    # The too-large recovery is labelled for its own reason, not the generic
    # "could not resume" one.
    assert all("could not resume" not in str(n.get("label", "")).lower()
               for n in notices), notices
    # The provider rejection is not surfaced as a fatal error to the user.
    assert not [p for k, p in seen if k == "error"]


def test_too_large_fresh_attempt_no_more_attempts_raises(tmp_path, monkeypatch,
                                                         freeda_home,
                                                         isolated_transcripts):
    """If the fresh session is also rejected, the turn fails rather than loop."""
    project = tmp_path / "project"
    project.mkdir()
    # Every invocation (session or not) reports the too-large error.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "opencode"
    script.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' '{\"type\":\"error\",\"error\":{\"type\":\"provider\","
        "\"message\":\"AI.Error.InvalidRequest: " + TOO_LARGE + "\"}}'\n"
        "exit 0\n",
        encoding="utf-8")
    script.chmod(0o755)
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: str(project))
    monkeypatch.setattr(code_backend, "native_session_bytes", lambda *a: -1)

    client = lqc.LocalLMClient()
    conv = client._code_conversation()
    code_backend.link_session(conv, "opencode", "ses_big", str(project))

    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": "do the thing"}],
        use_tools=True, provider=_provider(), host=client)

    with pytest.raises(lqc.APIError) as excinfo:
        asyncio.run(adapter.run(task))
    assert "larger than 4 MB" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# the predicate itself
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text", [
    "This request is larger than 4 MB, the most a free account can send.",
    "AI.Error.InvalidRequest: This request is larger than 4 MB",
    "opencode failed: Error: Request entity too large",
    "the request is too large for the provider",
    'Failed to drain Session cause="AI.Error: This request is larger than 4 MB"',
])
def test_too_large_markers_match(text):
    assert agent.opencode_request_too_large(text) is True


@pytest.mark.parametrize("text", [
    "",
    "AI.Error.RateLimit: Provider returned error",
    "Error: session not found",
    "Failed to drain Session",            # bare: also fronts a rate limit
    "AI.Error.InvalidRequest: bad tool schema",
    "opencode timed out: no output for 180s",
])
def test_too_large_markers_do_not_overmatch(text):
    assert agent.opencode_request_too_large(text) is False
