"""Phase C1 contract suite for the coding-agent adapters.

Phase C1 moved the three inline code-mode paths (``_run_opencode``,
``_run_codex``, ``_run_copilot``) into ``freeda_core.coding_agents`` behind one
interface, with no intended behaviour change. These tests pin the contract the
move has to keep:

* ``_run_code`` dispatches through ``coding_agents.adapter_for`` and returns the
  adapter's result dict unchanged.
* every adapter normalizes the same events, and every event carries the three
  reserved provenance keys (``parent_call_id``/``agent``/``child_session``).
* ``cancel()`` delegates to the host's ``abort()``.
* the OpenCode child gets ``FREEDA_PRINCIPAL``/``FREEDA_TIER`` in its env.
* the Codex timeout carry-over and account rotation still work.
* Copilot default-denies the permission kinds Freeda never grants, and
  ``FREEDA_COPILOT_PERMISSIONS=auto`` does not override that.

Each backend is scripted: OpenCode via the fake executable pattern from
``tests/test_opencode_error_detail.py``, Codex and Copilot via a fake module whose
``submit`` returns an already-resolved future.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
import time
import types
from pathlib import Path

import pytest

from freeda_app.cli import agent
from freeda_app.runtime import code_backend
from freeda_app.runtime import codex_accounts
from freeda_app.runtime import copilot_agent
from freeda_app.runtime import local_qwen_client as lqc
from freeda_app.runtime import usage_metrics
from freeda_core import coding_agents
from freeda_core.coding_agents import opencode as opencode_agent


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _provider(name: str = "opencode", model: str = "test/model"):
    return types.SimpleNamespace(name=name, model=model, api_key="",
                                 base_url="opencode" if name == "opencode" else "")


def _messages(text: str = "do the thing"):
    return [{"role": "user", "content": text}]


def _write_script(bindir: Path, lines: list[str], *, env_out: str | None = None) -> None:
    """A fake ``opencode`` that prints ``lines`` as JSON on stdout, exit 0."""
    bindir.mkdir(exist_ok=True)
    body = ["#!/bin/sh"]
    if env_out:
        body.append("printf '%s\\n' \"$FREEDA_PRINCIPAL\" \"$FREEDA_TIER\" > \"$FAKE_ENV_OUT\"")
    for line in lines:
        body.append("printf '%s\\n' '%s'" % (line, line))
    body.append("exit 0")
    script = bindir / "opencode"
    script.write_text("\n".join(body) + "\n", encoding="utf-8")
    script.chmod(0o755)


def _use_fake_opencode(monkeypatch, bindir: Path) -> None:
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    fa = lqc._agent()
    monkeypatch.setattr(fa, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(fa, "OPENCODE_AUTO", True)


class _FakeBackend:
    """Stands in for ``codex_agent``/``copilot_agent``'s singleton agent."""

    def __init__(self, result: dict, events: list[tuple[str, dict]] | None = None) -> None:
        self.result = result
        self.events = events or []
        self.calls: list[tuple[tuple, dict]] = []
        self.future: concurrent.futures.Future = concurrent.futures.Future()
        self.future.set_result(result)

    def submit(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        emit = kwargs.get("emit")
        if emit is not None:
            for kind, payload in self.events:
                emit(kind, payload)
        return self.future


# --------------------------------------------------------------------------- #
# flag and small contract pieces
# --------------------------------------------------------------------------- #
def test_code_native_reads_the_flag(monkeypatch):
    monkeypatch.delenv("FREEDA_CODE_NATIVE", raising=False)
    assert coding_agents.code_native() is False
    for on in ("1", "true", "yes", "on"):
        monkeypatch.setenv("FREEDA_CODE_NATIVE", on)
        assert coding_agents.code_native() is True, on
    for off in ("0", "false", "no", "off", ""):
        monkeypatch.setenv("FREEDA_CODE_NATIVE", off)
        assert coding_agents.code_native() is False, off


def test_stamp_events_adds_the_three_provenance_slots():
    seen: list[tuple[str, dict]] = []
    stamped = coding_agents.stamp_events(
        lambda kind, payload: seen.append((kind, payload)),
        parent_call_id="pc-1", agent="codex", child_session="cs-1")
    stamped("text", {"text": "hi"})
    assert seen == [("text", {"text": "hi", "parent_call_id": "pc-1",
                              "agent": "codex", "child_session": "cs-1"})]


def test_stamp_events_none_stays_none():
    assert coding_agents.stamp_events(None) is None


def test_adapter_for_dispatch_and_capabilities():
    opencode = coding_agents.adapter_for("opencode", None)
    codex = coding_agents.adapter_for("codex", None)
    copilot = coding_agents.adapter_for("copilot", None)
    assert (opencode.name, codex.name, copilot.name) == ("opencode", "codex", "copilot")
    # An unknown name keeps the historical default: OpenCode.
    assert coding_agents.adapter_for("", None).name == "opencode"
    # Only OpenCode injects recall; only Codex/Copilot report usage.
    assert opencode.capabilities().injects_recall is True
    assert codex.capabilities().reports_usage is True
    assert copilot.capabilities().permission_prompts is True


# --------------------------------------------------------------------------- #
# _run_code dispatch (requirement 2)
# --------------------------------------------------------------------------- #
def test_run_code_dispatches_through_adapter(monkeypatch, freeda_home):
    client = lqc.LocalLMClient()
    monkeypatch.setattr(code_backend, "backend", lambda: "codex")

    captured: dict = {}

    class _Stub:
        async def run(self, task):
            captured["task"] = task
            return coding_agents.CodeResult({"marker": 1}, backend="codex")

    monkeypatch.setattr(coding_agents, "adapter_for",
                        lambda name, host: captured.update(name=name) or _Stub())

    provider = _provider("codex")
    result = asyncio.run(client._run_code(_messages(), True, None, provider))
    assert result == {"marker": 1}                      # payload returned verbatim
    assert captured["name"] == "codex"
    assert captured["task"].provider is provider
    assert captured["task"].host is client


# --------------------------------------------------------------------------- #
# OpenCode adapter (scripted exe)
# --------------------------------------------------------------------------- #
_OPENCODE_LINES = [
    '{"type":"session","sessionID":"ses_test"}',
    '{"type":"text","part":{"id":"t1","text":"Hello "}}',
    '{"type":"text","part":{"id":"t1","text":"Hello world"}}',
    '{"type":"reasoning","part":{"id":"r1","text":"thinking"}}',
    '{"type":"tool","part":{"id":"c1","tool":"bash",'
    '"state":{"status":"running","input":{"cmd":"ls"}}}}',
    '{"type":"tool","part":{"id":"c1","tool":"bash",'
    '"state":{"status":"completed","output":"a.txt"}}}',
]


def test_opencode_adapter_normalizes_events_and_result(tmp_path, monkeypatch,
                                                       freeda_home, isolated_transcripts):
    bindir = tmp_path / "bin"
    _write_script(bindir, _OPENCODE_LINES)
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: "")

    client = lqc.LocalLMClient()
    adapter = coding_agents.adapter_for("opencode", client)
    seen: list[tuple[str, dict]] = []
    task = coding_agents.CodeTask(
        messages=_messages("what is 2+2"), use_tools=True, provider=_provider(),
        host=client, on_event=lambda k, p: seen.append((k, p)),
        parent_call_id="pc-9", agent="opencode", child_session="cs-9")

    result = asyncio.run(adapter.run(task))

    kinds = [k for k, _ in seen]
    assert "model" in kinds and "opencode_session" in kinds
    assert kinds.count("text") == 2 and "reasoning" in kinds
    assert "tool_start" in kinds and "tool_end" in kinds

    text = "".join(p["text"] for k, p in seen if k == "text")
    assert text == "Hello world"
    tool_start = next(p for k, p in seen if k == "tool_start")
    tool_end = next(p for k, p in seen if k == "tool_end")
    assert tool_start["name"] == "bash" and tool_start["call_id"] == "c1"
    assert tool_end["result"] == "a.txt" and tool_end["error"] is False

    # Requirement 3: every event carries the three provenance slots.
    assert all(p["parent_call_id"] == "pc-9" and p["agent"] == "opencode"
               and p["child_session"] == "cs-9" for _, p in seen)

    payload = result.payload
    assert payload["object"] == "chat.completion"
    assert payload["id"] == "ses_test"
    assert payload["route"] == "opencode" and payload["provider"] == "opencode"
    assert payload["choices"][0]["message"]["content"] == "Hello world"
    assert payload["tools_used"] == ["bash"]
    assert payload["usage"]["total_tokens"] > 0 and "_context" in payload


def test_opencode_adapter_stops_on_the_final_step(tmp_path, monkeypatch,
                                                  freeda_home, isolated_transcripts):
    """``turn_done`` finalises the turn and stops reading (incident 004).

    OpenCode's final step ends with ``reason=stop``; a later line must not be
    folded in, and the host is told the answer is final so a late outer timeout
    never continues the turn.
    """
    bindir = tmp_path / "bin"
    _write_script(bindir, [
        '{"type":"session","sessionID":"ses_root"}',
        '{"type":"text","part":{"id":"t1","text":"the answer"}}',
        '{"type":"step-finish","part":{"id":"s1","reason":"stop"}}',
        '{"type":"text","part":{"id":"t2","text":"IGNORED"}}',
    ])
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: "")

    client = lqc.LocalLMClient()
    adapter = coding_agents.adapter_for("opencode", client)
    seen: list[tuple[str, dict]] = []
    task = coding_agents.CodeTask(
        messages=_messages("hi"), use_tools=True, provider=_provider(),
        host=client, on_event=lambda k, p: seen.append((k, p)))

    result = asyncio.run(adapter.run(task))

    assert "".join(p["text"] for k, p in seen if k == "text") == "the answer"
    assert client._code_final is True
    assert result.payload["choices"][0]["message"]["content"] == "the answer"


def test_code_resume_carries_the_structured_blocks():
    """A timed-out code turn's text parts stay apart, not one flat run-on."""
    client = lqc.LocalLMClient()
    client._code_session = "ses_carry"
    client._code_streamed = ["first part", "second part"]
    client._code_blocks = [
        {"type": "text", "text": "first part"},
        {"type": "reasoning", "text": "thinking"},
        {"type": "text", "text": "second part"},
    ]

    client._queue_code_resume(600.0)

    assert client._code_resume["partial"] == "first partsecond part"  # legacy field
    assert client._code_resume["blocks"][1]["type"] == "reasoning"
    assert [b["text"] for b in client._code_resume["blocks"]
            if b["type"] == "text"] == ["first part", "second part"]


def test_opencode_adapter_keeps_carried_blocks_apart(tmp_path, monkeypatch,
                                                     freeda_home, isolated_transcripts):
    """A resume must not glue a timed-out attempt's narration into one block."""
    bindir = tmp_path / "bin"
    _write_script(bindir, [
        '{"type":"session","sessionID":"ses_carry"}',
        '{"type":"text","part":{"id":"t9","text":"final answer"}}',
        '{"type":"step-finish","part":{"id":"s9","reason":"stop"}}',
    ])
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: "")

    captured: dict[str, object] = {}
    real_append = code_backend.append_turn

    def spy(conv, backend, role, content, **kwargs):
        if role == "assistant":
            captured.update(content=content, blocks=kwargs.get("blocks"))
        return real_append(conv, backend, role, content, **kwargs)

    monkeypatch.setattr(code_backend, "append_turn", spy)

    client = lqc.LocalLMClient()
    client._code_resume = {
        "session": "ses_carry",
        "partial": "first partsecond part",
        "record": "the original request",
        "blocks": [
            {"type": "text", "text": "first part"},
            {"type": "reasoning", "text": "thinking"},
            {"type": "text", "text": "second part"},
        ],
    }
    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(messages=_messages(), provider=_provider(),
                                  host=client)

    result = asyncio.run(adapter.run(task))

    assert result.payload["choices"][0]["message"]["content"] == "final answer"
    assert captured["content"] == "final answer"
    text_blocks = [b["text"] for b in captured["blocks"] if b["type"] == "text"]
    assert text_blocks == ["first part", "second part", "final answer"]


def test_opencode_adapter_legacy_resume_partial_still_carried(tmp_path, monkeypatch,
                                                              freeda_home, isolated_transcripts):
    """Resume state without blocks keeps the old flat-partial fallback."""
    bindir = tmp_path / "bin"
    _write_script(bindir, [
        '{"type":"session","sessionID":"ses_legacy"}',
        '{"type":"text","part":{"id":"t1","text":"final answer"}}',
        '{"type":"step-finish","part":{"id":"s1","reason":"stop"}}',
    ])
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: "")

    captured: dict[str, object] = {}
    real_append = code_backend.append_turn

    def spy(conv, backend, role, content, **kwargs):
        if role == "assistant":
            captured.update(content=content, blocks=kwargs.get("blocks"))
        return real_append(conv, backend, role, content, **kwargs)

    monkeypatch.setattr(code_backend, "append_turn", spy)

    client = lqc.LocalLMClient()
    client._code_resume = {"session": "ses_legacy", "partial": "half an answer ",
                           "record": "the original request"}
    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(messages=_messages(), provider=_provider(),
                                  host=client)

    asyncio.run(adapter.run(task))

    text_blocks = [b["text"] for b in captured["blocks"] if b["type"] == "text"]
    assert text_blocks == ["half an answer ", "final answer"]


def test_streamed_code_result_closes_a_finished_turn():
    """A complete streamed answer becomes the result instead of a continuation."""
    client = lqc.LocalLMClient()
    client._code_streamed = ["done: ", "all steps passed"]
    client._code_session = "ses_x"
    client._current_turn_provider = _provider()

    result = client._streamed_code_result()

    assert result["choices"][0]["message"]["content"] == "done: all steps passed"
    assert result["id"] == "ses_x"
    assert result["route"] == "opencode"
    assert result["choices"][0]["finish_reason"] == "stop"


def test_opencode_adapter_keeps_the_first_session_id(tmp_path, monkeypatch,
                                                     freeda_home, isolated_transcripts):
    """A later, different session id must not take the turn over.

    The first id OpenCode reports is the turn's own session; a later one is a
    subagent child. Keeping the first is the incident-001 guard (see
    ``docs/INCIDENTS.md``).
    """
    bindir = tmp_path / "bin"
    _write_script(bindir, [
        '{"type":"session","sessionID":"ses_root"}',
        '{"type":"text","part":{"id":"t1","text":"hi"}}',
        '{"type":"session","sessionID":"ses_child"}',
        '{"type":"text","part":{"id":"t2","text":" there"}}',
    ])
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: "")

    client = lqc.LocalLMClient()
    adapter = coding_agents.adapter_for("opencode", client)
    seen: list[tuple[str, dict]] = []
    task = coding_agents.CodeTask(
        messages=_messages("hi"), use_tools=True, provider=_provider(),
        host=client, on_event=lambda k, p: seen.append((k, p)))

    result = asyncio.run(adapter.run(task))

    reported = [p["session_id"] for k, p in seen if k == "opencode_session"]
    assert reported == ["ses_root"]
    assert result.payload["id"] == "ses_root"


def test_opencode_rotation_moves_the_pin(tmp_path, monkeypatch,
                                         freeda_home, isolated_transcripts):
    """A deliberate rotation starts a fresh session and must move the pin.

    Fix 2 pins the first session, so the rotation path switches the pin with
    ``set_backend_session`` instead of a plain link (which a pin would ignore).
    """
    bindir = tmp_path / "bin"
    _write_script(bindir, [
        '{"type":"session","sessionID":"ses_new"}',
        '{"type":"text","part":{"id":"t1","text":"fresh"}}',
    ])
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()
    # A long-lived session: enough turns that the adapter rotates it.
    for _ in range(6):
        code_backend.link_session(conv, "opencode", "ses_old", str(folder))
    monkeypatch.setattr(lqc, "OPENCODE_SESSION_TURNS", 5)
    assert code_backend.session_for(conv, "opencode", str(folder)) == "ses_old"

    client = lqc.LocalLMClient()
    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(
        messages=_messages("again"), use_tools=True, provider=_provider(),
        host=client)

    asyncio.run(adapter.run(task))

    # The fresh session replaced the pinned one.
    assert code_backend.session_for(conv, "opencode", str(folder)) == "ses_new"


def test_opencode_child_env_carries_principal_and_tier(tmp_path, monkeypatch,
                                                       freeda_home, isolated_transcripts):
    bindir = tmp_path / "bin"
    env_out = tmp_path / "env.txt"
    _write_script(bindir, ['{"type":"text","part":{"id":"t1","text":"ok"}}'],
                  env_out=str(env_out))
    _use_fake_opencode(monkeypatch, bindir)
    monkeypatch.setenv("FAKE_ENV_OUT", str(env_out))
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: "")
    monkeypatch.setattr(opencode_agent, "_tier_name", lambda: "utility")

    client = lqc.LocalLMClient()
    client._turn_principal = types.SimpleNamespace(id="agent-42")
    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(messages=_messages(), use_tools=True,
                                  provider=_provider(), host=client)
    asyncio.run(adapter.run(task))

    lines = env_out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "agent-42"
    assert lines[1] == "utility"


def test_adapter_cancel_delegates_to_host_abort(monkeypatch, freeda_home):
    client = lqc.LocalLMClient()
    calls = {"n": 0}
    monkeypatch.setattr(client, "abort", lambda: calls.__setitem__("n", calls["n"] + 1) or True)
    for name in ("opencode", "codex", "copilot"):
        assert coding_agents.adapter_for(name, client).cancel() is True
    assert calls["n"] == 3


# --------------------------------------------------------------------------- #
# Codex adapter (fake module)
# --------------------------------------------------------------------------- #
def _fake_codex(monkeypatch, result, events=None):
    fake = _FakeBackend(result, events)
    from freeda_app.runtime import codex_agent
    monkeypatch.setattr(codex_agent, "available", lambda: True)
    monkeypatch.setattr(codex_agent, "agent", lambda: fake)
    return fake


_CODEX_RESULT = {
    "text": "did the thing", "model": "gpt-x", "session": "sess-1",
    "usage": {"input_tokens": 10, "output_tokens": 5},
    "context": {"used": 15, "limit": 1000}, "tools": ["bash"],
}


def test_codex_adapter_result_and_usage_recording(monkeypatch, freeda_home,
                                                  isolated_transcripts):
    events = [("text", {"text": "did the thing"}),
              ("tool_start", {"name": "bash", "args": {}, "call_id": "x"})]
    fake = _fake_codex(monkeypatch, dict(_CODEX_RESULT), events)
    recorded: list[dict] = []
    monkeypatch.setattr(usage_metrics, "record_turn",
                        lambda **kw: recorded.append(kw))

    client = lqc.LocalLMClient()
    seen: list[tuple[str, dict]] = []
    adapter = coding_agents.adapter_for("codex", client)
    task = coding_agents.CodeTask(messages=_messages(), provider=None, host=client,
                                  on_event=lambda k, p: seen.append((k, p)),
                                  parent_call_id="pc-c", agent="codex",
                                  child_session="cs-c")
    result = asyncio.run(adapter.run(task))

    payload = result.payload
    assert payload["route"] == "codex" and payload["provider"] == "codex"
    assert payload["id"] == "sess-1" and payload["model"] == "gpt-x"
    assert payload["choices"][0]["message"]["content"] == "did the thing"
    assert payload["tools_used"] == ["bash"]
    assert payload["cwd"] == code_backend.workdir()
    assert client.last_usage_session == "sess-1"
    assert client.last_usage_source == "codex"
    assert recorded and recorded[0]["source"] == "codex"
    assert recorded[0]["usage"]["completion_tokens"] == 5
    # Events the backend emitted through ``emit`` carry the provenance slots.
    assert [k for k, _ in seen] == ["prompt_details", "text", "tool_start"]
    assert seen[0][1]["system_label"]
    assert seen[0][1]["system_prompt"]
    assert all(p["agent"] == "codex" and p["child_session"] == "cs-c" for _, p in seen)
    # The whole request is handed to the atomic submit call, not split.
    args, kwargs = fake.calls[0]
    assert args[0] == "do the thing"
    assert kwargs["conversation"] == client._code_conversation()


def test_codex_adapter_timeout_carry_over(monkeypatch, freeda_home,
                                          isolated_transcripts):
    fake = _fake_codex(monkeypatch, {"text": "done", "session": "sess-2"})
    monkeypatch.setattr(usage_metrics, "record_turn", lambda **kw: None)

    client = lqc.LocalLMClient()
    client._code_resume = {"session": "sess-1", "partial": "half an answer ",
                           "record": "the original request"}
    adapter = coding_agents.adapter_for("codex", client)
    task = coding_agents.CodeTask(messages=_messages(), provider=None, host=client)
    result = asyncio.run(adapter.run(task))

    # The streamed text is kept and the continuation tells Codex to carry on.
    assert result.payload["choices"][0]["message"]["content"] == "half an answer \n\ndone"
    assert client._code_resume is None                     # consumed once
    args, kwargs = fake.calls[0]
    assert lqc.CODE_CONTINUE in args[0]
    assert "half an answer" in args[0]
    assert kwargs["record"] == "the original request"


# --------------------------------------------------------------------------- #
# Copilot adapter (fake module)
# --------------------------------------------------------------------------- #
def test_copilot_adapter_result(monkeypatch, freeda_home, isolated_transcripts):
    fake = _FakeBackend({
        "text": "patched it", "model": "gpt-5", "session": "cp-1",
        "usage": {"input_tokens": 4, "output_tokens": 6},
        "context": {"used": 10, "limit": 2000}, "tools": ["read"],
        "title": "a title", "cost": 0.02,
    })
    from freeda_app.runtime import copilot_agent as cp
    monkeypatch.setattr(cp, "available", lambda: True)
    monkeypatch.setattr(cp, "agent", lambda: fake)
    recorded: list[dict] = []
    monkeypatch.setattr(usage_metrics, "record_turn",
                        lambda **kw: recorded.append(kw))

    client = lqc.LocalLMClient()
    adapter = coding_agents.adapter_for("copilot", client)
    task = coding_agents.CodeTask(messages=_messages(), provider=None, host=client)
    result = asyncio.run(adapter.run(task))

    payload = result.payload
    assert payload["route"] == "copilot" and payload["provider"] == "copilot"
    assert payload["id"] == "cp-1"
    assert payload["choices"][0]["message"]["content"] == "patched it"
    assert payload["tools_used"] == ["read"]
    assert client.last_usage_session == "cp-1"
    assert recorded and recorded[0]["source"] == "copilot"
    assert recorded[0]["cost"] == 0.02 and recorded[0]["title"] == "a title"
    _args, kwargs = fake.calls[0]
    assert kwargs["record"] == "do the thing"


# --------------------------------------------------------------------------- #
# Copilot permission policy (requirement 5)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("kind", sorted(copilot_agent.DEFAULT_DENY_PERMISSIONS))
def test_copilot_default_denies_unhandled_kinds(kind):
    from copilot.generated.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject
    agent_obj = copilot_agent.CopilotCodeAgent()
    req = types.SimpleNamespace(kind=kind)
    decision = asyncio.run(agent_obj._on_permission(req, None))
    assert isinstance(decision, PermissionDecisionReject)
    assert kind in decision.feedback
    assert not isinstance(decision, PermissionDecisionApproveOnce)


def test_copilot_deny_set_is_the_seven_unhandled_kinds():
    assert copilot_agent.DEFAULT_DENY_PERMISSIONS == frozenset({
        "custom-tool", "extension-env-access", "extension-management",
        "extension-permission-access", "hook", "memory", "workflow"})


def test_copilot_auto_does_not_override_default_deny(monkeypatch):
    from copilot.generated.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject
    monkeypatch.setenv("FREEDA_COPILOT_PERMISSIONS", "auto")
    agent_obj = copilot_agent.CopilotCodeAgent()
    assert isinstance(asyncio.run(agent_obj._on_permission(
        types.SimpleNamespace(kind="hook"), None)), PermissionDecisionReject)
    # Handled kinds still auto-approve under the same flag.
    assert isinstance(asyncio.run(agent_obj._on_permission(
        types.SimpleNamespace(kind="read"), None)), PermissionDecisionApproveOnce)


def test_copilot_read_is_approved_with_no_ui(monkeypatch):
    from copilot.generated.rpc import PermissionDecisionApproveOnce
    from freeda_app.runtime import approvals
    monkeypatch.delenv("FREEDA_COPILOT_PERMISSIONS", raising=False)
    monkeypatch.setattr(approvals.BROKER, "has_sink", lambda: False)
    agent_obj = copilot_agent.CopilotCodeAgent()
    decision = asyncio.run(agent_obj._on_permission(
        types.SimpleNamespace(kind="read", path="/tmp/x"), None))
    assert isinstance(decision, PermissionDecisionApproveOnce)


# --------------------------------------------------------------------------- #
# Codex quota classification and rotation (requirement 7)
# --------------------------------------------------------------------------- #
def test_codex_classify_maps_quota_rate_and_auth():
    assert codex_accounts.classify("usageLimitExceeded", "") == codex_accounts.QUOTA
    assert codex_accounts.classify("", "Usage limit reached") == codex_accounts.QUOTA
    assert codex_accounts.classify("rateLimitExceeded", "") == codex_accounts.RATE
    assert codex_accounts.classify("", "rate limit exceeded") == codex_accounts.RATE
    assert codex_accounts.classify("unauthorized", "") == codex_accounts.AUTH
    assert codex_accounts.classify("", "") == ""


def test_codex_pick_skips_a_cooled_alias(monkeypatch, tmp_path):
    freeda = tmp_path / ".freeda"
    switch = tmp_path / "switch"
    monkeypatch.setattr(codex_accounts, "_freeda_dir", lambda: freeda)
    monkeypatch.setattr(codex_accounts, "switch_root", lambda: switch)
    for alias in ("a", "b"):
        (switch / alias).mkdir(parents=True)
        (switch / alias / "auth.json").write_text("{}", encoding="utf-8")
    assert codex_accounts.aliases() == ["a", "b"]
    assert codex_accounts.set_chain(["a", "b"]) == ["a", "b"]
    assert codex_accounts.pick() == "a"

    # Quota-cool alias "a": the chain rotates to "b".
    codex_accounts.cooldown("a", time.time() + 3600, codex_accounts.QUOTA)
    assert codex_accounts.blocked_until("a") > 0
    assert codex_accounts.pick() == "b"
    assert codex_accounts.pick(exclude=("b",)) is None
