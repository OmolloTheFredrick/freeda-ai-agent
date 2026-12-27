"""Phase C3 tests: all three code backends on the native ``code_task`` path.

Spec §22 C3. Covers:

* the narrowed grant compiled to Codex's sandbox/approval policy;
* the grant consulted for every Copilot permission kind (all 12), with
  "unhandled" kinds still default-denied;
* ``needs_approval`` and the per-task token/cost caps reported as statuses;
* cancellation on Codex and Copilot (the tracked ``submit`` future);
* quota fail-over to the next agent, allowed only before any tool ran;
* taint and one-task-per-tree across agents;
* a small native-mode eval: the real adapters against fake Codex/Copilot SDK
  objects in a scratch repo.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
import types

import pytest

from freeda_app.runtime import approvals
from freeda_app.runtime import code_backend
from freeda_app.tools import code_task_tools
from freeda_app.runtime import codex_agent
from freeda_app.runtime import copilot_agent
from freeda_app.runtime import local_qwen_client as lqc
from freeda_app.tools import memory_file_tools
from freeda_core import access, coding_agents
from freeda_core.coding_agents import base
from freeda_core.coding_agents.codex import CodexAgent
from freeda_core.coding_agents.copilot import CopilotAgent

from test_code_native import _DummyClient, _repo, _text


@pytest.fixture(autouse=True)
def _reset_task_state(monkeypatch):
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    code_task_tools._HOST["client"] = None
    code_task_tools._PARENT["turn"] = None
    memory_file_tools.set_tainted(False)
    yield
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    memory_file_tools.set_tainted(False)


# --------------------------------------------------------------------------- #
# fakes
# --------------------------------------------------------------------------- #
class _Grant:
    """Just enough of ``AgentGrant`` for the adapters."""

    def __init__(self, allow=(), lineage="main.code"):
        self.allow = tuple(allow)
        self.lineage = lineage

    def allows(self, tool):
        return str(tool) in self.allow

    def denial_reason(self, tool):
        return f"tier 'code' does not grant {tool}"


class _ScriptedAdapter:
    """A scripted coding-agent adapter used through ``code_task``."""

    def __init__(self, *, text="done", tools=(), extra=None, error=None,
                 events=(), delay=0.0):
        self.text = text
        self.tools = list(tools)
        self.extra = dict(extra or {})
        self.error = error
        self.events = list(events)
        self.delay = delay
        self.cancelled = False
        self.runs = 0
        self.task = None

    async def run(self, task, on_event=None):
        self.runs += 1
        self.task = task
        if on_event is not None:
            on_event("session", {"session_id": "ses_c3"})
            for kind, payload in self.events:
                on_event(kind, payload)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        payload = {
            "id": "ses_c3", "object": "chat.completion", "model": "fake",
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": self.text},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": 1}, "tools_used": list(self.tools),
            "route": "fake", "provider": "fake",
        }
        payload.update(self.extra)
        return coding_agents.CodeResult(payload, backend=task.agent or "fake")

    def cancel(self):
        self.cancelled = True
        return True


def _wire(monkeypatch, repo, adapters, client=None):
    if not isinstance(adapters, dict):
        adapters = {"fake": adapters}
    monkeypatch.setattr(code_backend, "folder", lambda: str(repo))
    monkeypatch.setattr(code_backend, "workdir", lambda: str(repo))
    monkeypatch.setattr(code_backend, "backend", lambda: "fake")
    monkeypatch.setattr(code_backend, "settings", lambda: {
        "codex_model": "gpt-5", "copilot_model": "gpt-5"})
    code_task_tools._HOST["client"] = client or _DummyClient()
    monkeypatch.setattr(
        coding_agents, "adapter_for",
        lambda name, host: adapters.get(name) or next(iter(adapters.values())))


# --------------------------------------------------------------------------- #
# grant → Codex sandbox / approval policy
# --------------------------------------------------------------------------- #
def test_grant_maps_to_codex_sandbox_and_approval():
    assert base.codex_sandbox(None) == ""
    assert base.codex_approval_policy(None) == ""
    assert base.codex_sandbox(_Grant(allow=("read", "exec"))) == "read-only"
    assert base.codex_sandbox(_Grant(allow=("write",))) == "workspace-write"
    assert base.codex_approval_policy(_Grant(allow=("write",))) == "on-request"
    # danger-full-access is an explicit owner override, never derived.
    for grant in (_Grant(allow=("*",)), _Grant(allow=("write", "exec"))):
        assert base.codex_sandbox(grant) != "danger-full-access"


def test_grant_write_and_shell_helpers():
    grant = _Grant(allow=("write",))
    assert base.grant_can_write(grant) is True
    assert base.grant_can_shell(grant) is False
    assert base.grant_can_shell(_Grant(allow=("exec",))) is True
    assert base.grant_allows(None, "anything") is True


def test_permission_tool_covers_all_twelve_kinds():
    kinds = ("shell", "write", "read", "mcp", "url", "memory", "custom-tool",
             "hook", "extension-management", "workflow",
             "extension-permission-access", "extension-env-access")
    assert {base.permission_tool(k) for k in kinds} == {
        "exec", "write", "read", "mcp", "web_fetch", "memory", "custom-tool",
        "hook", "extension-management", "workflow",
        "extension-permission-access", "extension-env-access"}
    assert set(copilot_agent.DEFAULT_DENY_PERMISSIONS) == set(kinds) - {
        "shell", "write", "read", "mcp", "url"}


# --------------------------------------------------------------------------- #
# Codex adapter: grant in, needs_approval/limit out
# --------------------------------------------------------------------------- #
class _FakeSdkAgent:
    name = "fake-sdk"

    def __init__(self, result):
        self.result = dict(result)
        self.calls = []

    def submit(self, prompt, **kw):
        self.calls.append((prompt, kw))
        future = concurrent.futures.Future()
        future.set_result(dict(self.result))
        return future


def _codex_result(**extra):
    payload = {"session": "t1", "text": "codex done", "model": "gpt-5",
               "usage": {"input_tokens": 10, "output_tokens": 2},
               "context": {"used": 12, "limit": 1000}, "tools": [],
               "error": "", "needs_approval": None, "limit": ""}
    payload.update(extra)
    return payload


def _run_adapter(monkeypatch, repo, module, fake, adapter, grant=None,
                 max_tokens=0, max_cost=0.0):
    monkeypatch.setattr(module, "available", lambda: True)
    monkeypatch.setattr(module, "agent", lambda: fake)
    monkeypatch.setattr(code_backend, "workdir", lambda: str(repo))
    monkeypatch.setattr(code_backend, "folder", lambda: str(repo))
    monkeypatch.setattr(code_backend, "settings", lambda: {
        "codex_model": "gpt-5", "copilot_model": "gpt-5"})
    host = code_task_tools._TaskHost(_DummyClient(), access.OWNER_LOCAL)
    task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": "hello"}], host=host,
        parent_call_id="c1", agent=adapter.name, grant=grant,
        max_tokens=max_tokens, max_cost=max_cost)
    return asyncio.run(adapter.run(task))


def test_codex_adapter_passes_the_grant_and_reports_the_denial(monkeypatch,
                                                               freeda_home, tmp_path):
    repo = _repo(tmp_path)
    grant = _Grant(allow=("read",))
    fake = _FakeSdkAgent(_codex_result(
        needs_approval={"method": "item/fileChange/requestApproval",
                        "tool": "write", "reason": "tier 'code' does not grant write"}))
    payload = _run_adapter(monkeypatch, repo, codex_agent, fake, CodexAgent(None),
                           grant=grant, max_tokens=25)
    _prompt, kw = fake.calls[0]
    assert kw["grant"] is grant
    assert kw["sandbox"] == "read-only"
    assert kw["approval_policy"] == "on-request"
    assert kw["max_tokens"] == 25
    assert payload.payload["status"] == "needs_approval"
    assert payload.payload["needs_approval"]["tool"] == "write"


def test_codex_adapter_flag_zero_payload_is_unchanged(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    fake = _FakeSdkAgent(_codex_result())
    payload = _run_adapter(monkeypatch, repo, codex_agent, fake, CodexAgent(None))
    _prompt, kw = fake.calls[0]
    assert kw["grant"] is None and kw["sandbox"] == "" and kw["approval_policy"] == ""
    assert "needs_approval" not in payload.payload
    assert "status" not in payload.payload and "limit" not in payload.payload


# --------------------------------------------------------------------------- #
# Copilot adapter + permissions
# --------------------------------------------------------------------------- #
def test_copilot_adapter_passes_the_grant_and_reports_the_limit(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    grant = _Grant(allow=("read", "write"))
    fake = _FakeSdkAgent({
        "session": "c1", "text": "copilot done", "model": "gpt-5",
        "usage": {"input_tokens": 3, "output_tokens": 1}, "cost": 0.2,
        "context": {"used": 4, "limit": 1000}, "tools": [], "title": "",
        "error": "", "needs_approval": None, "limit": "cost"})
    payload = _run_adapter(monkeypatch, repo, copilot_agent, fake,
                           CopilotAgent(None), grant=grant, max_cost=0.1)
    _prompt, kw = fake.calls[0]
    assert kw["grant"] is grant and kw["max_cost"] == 0.1
    assert payload.payload["status"] == "limit"
    assert payload.payload["limit"] == "cost"


def _permission(agent, kind, grant, *, sid="s1", env=None):
    turn = copilot_agent._Turn(lambda *a, **k: None, "auto")
    turn.grant = grant
    agent._turns[sid] = turn
    req = types.SimpleNamespace(kind=kind, intention="because", file_name="a.py",
                                diff="+x", path="/tmp/a.py", url="https://x.y/z",
                                full_command_text="ls", commands=[],
                                server_name="srv", tool_name="t", tool_title="T",
                                args="{}")
    invocation = {"session_id": sid}
    return asyncio.run(agent._on_permission(req, invocation)), turn


@pytest.fixture
def no_sinks(monkeypatch):
    monkeypatch.setattr(approvals.BROKER, "_sinks", [])


def test_copilot_permission_denied_by_grant_records_needs_approval(no_sinks):
    grant = _Grant(allow=("read",))
    decision, turn = _permission(copilot_agent.CopilotCodeAgent(), "write", grant)
    assert type(decision).__name__ == "PermissionDecisionReject"
    assert "does not grant write" in decision.feedback
    assert turn.denied == {"kind": "write", "tool": "write",
                           "reason": "tier 'code' does not grant write"}


@pytest.mark.parametrize("kind", ["shell", "write", "read", "url", "mcp"])
def test_copilot_permission_allowed_by_grant_still_asks_the_owner(no_sinks, kind,
                                                                  monkeypatch):
    # Even FREEDA_COPILOT_PERMISSIONS=auto cannot widen a narrowed grant.
    monkeypatch.setenv("FREEDA_COPILOT_PERMISSIONS", "auto")
    grant = _Grant(allow=("read", "write", "exec", "web_fetch", "mcp"))
    decision, turn = _permission(copilot_agent.CopilotCodeAgent(), kind, grant)
    assert type(decision).__name__ == "PermissionDecisionReject"
    assert "No one is available" in decision.feedback
    assert turn.denied == {}


@pytest.mark.parametrize("kind", sorted(copilot_agent.DEFAULT_DENY_PERMISSIONS))
def test_copilot_unhandled_kinds_default_deny_even_with_a_wide_grant(no_sinks, kind):
    grant = _Grant(allow=("*",))
    decision, _turn = _permission(copilot_agent.CopilotCodeAgent(), kind, grant)
    assert type(decision).__name__ == "PermissionDecisionReject"
    assert "does not grant" in decision.feedback


def test_copilot_flag_zero_keeps_env_auto_and_read_auto_approve(no_sinks, monkeypatch):
    monkeypatch.setenv("FREEDA_COPILOT_PERMISSIONS", "auto")
    decision, _turn = _permission(copilot_agent.CopilotCodeAgent(), "write", None)
    assert type(decision).__name__ == "PermissionDecisionApproveOnce"
    monkeypatch.delenv("FREEDA_COPILOT_PERMISSIONS")
    decision, _turn = _permission(copilot_agent.CopilotCodeAgent(), "read", None)
    assert type(decision).__name__ == "PermissionDecisionApproveOnce"


def test_copilot_describe_adds_the_chain_label():
    req = types.SimpleNamespace(kind="write", intention="edit", file_name="a.py",
                                diff="+x")
    fields, _target = copilot_agent.CopilotCodeAgent._describe(req, _Grant(allow=("write",)))
    assert {"label": "chain", "value": "main.code", "icon": "git-branch"} in fields["meta"]


def test_copilot_cost_cap_stops_the_turn():
    agent = copilot_agent.CopilotCodeAgent()
    turn = copilot_agent._Turn(lambda *a, **k: None, "auto")
    turn.max_cost = 0.01
    turn.sent = True
    event = types.SimpleNamespace(type="assistant.usage",
                                  data=types.SimpleNamespace(cost=0.05,
                                                             input_tokens=1,
                                                             output_tokens=1))
    agent._on_event(turn, event)
    assert turn.limit == "cost"
    assert "cost cap" in turn.error


# --------------------------------------------------------------------------- #
# cancellation via the tracked future
# --------------------------------------------------------------------------- #
def test_codex_and_copilot_cancel_the_tracked_future():
    host = types.SimpleNamespace(abort=lambda: False)
    for cls in (CodexAgent, CopilotAgent):
        adapter = cls(host)
        future = concurrent.futures.Future()
        adapter._future = future
        assert adapter.cancel() is True
        assert future.cancelled() is True


@pytest.mark.parametrize("name", ["codex", "copilot"])
def test_code_task_cancel_stops_the_agent(monkeypatch, freeda_home, tmp_path, name):
    repo = _repo(tmp_path)
    adapter = _ScriptedAdapter(delay=5.0)
    _wire(monkeypatch, repo, {"fake": adapter, name: adapter})
    monkeypatch.setattr(code_task_tools, "_candidates", lambda agent: [name])

    async def scenario():
        with access.use(access.OWNER_LOCAL):
            running = asyncio.create_task(code_task_tools.CodeTaskTool().execute(
                "call-c", {"brief": "go"}))
            for _ in range(100):
                if code_task_tools._ACTIVE:
                    break
                await asyncio.sleep(0.02)
            task = code_task_tools._TASKS[
                code_task_tools._ACTIVE[os.path.realpath(str(repo))]]
            task.cancel_requested = True
            await code_task_tools._kill(task)
            return await running

    out = asyncio.run(scenario())
    assert "status=cancelled" in _text(out)
    assert adapter.cancelled is True
    assert code_task_tools._ACTIVE == {}


# --------------------------------------------------------------------------- #
# code_task: grant/limits threading, quota fail-over, needs_approval
# --------------------------------------------------------------------------- #
def test_code_task_threads_the_grant_and_caps(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    grant = _Grant(allow=("read",))
    monkeypatch.setattr(code_task_tools, "_task_grant",
                        lambda: (grant, access.OWNER_LOCAL))
    adapter = _ScriptedAdapter()
    _wire(monkeypatch, repo, adapter)
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c1", {"brief": "x", "agent": "codex", "max_tokens": 123,
                   "max_cost": 1.5}))
    assert adapter.task.grant is grant
    assert adapter.task.max_tokens == 123
    assert adapter.task.max_cost == 1.5
    assert "status=complete" in _text(out)


def test_code_task_auto_quota_failure_moves_to_the_next_agent(monkeypatch,
                                                              freeda_home, tmp_path):
    repo = _repo(tmp_path)
    first = _ScriptedAdapter(error=lqc.APIError("Codex request failed: HTTP 402 quota"))
    second = _ScriptedAdapter(text="second agent")
    _wire(monkeypatch, repo, {"codex": first, "copilot": second})
    monkeypatch.setattr(code_task_tools, "_candidates",
                        lambda agent: ["codex", "copilot"])
    captured = []
    client = _DummyClient()
    client._code_task_emit = lambda kind, payload: captured.append((kind, payload))
    code_task_tools._HOST["client"] = client

    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c2", {"brief": "x", "agent": "auto"}))

    assert first.runs == 1 and second.runs == 1
    assert "second agent" in _text(out)
    task = next(iter(code_task_tools._TASKS.values()))
    assert task.status == "complete" and task.backend == "copilot"
    assert any(k == "notice" and "out of quota" in str(p.get("label"))
               for k, p in captured)


def test_code_task_does_not_rotate_after_a_tool_ran(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    first = _ScriptedAdapter(error=lqc.APIError("copilot request failed: HTTP 402"),
                             events=[("tool_start", {"name": "exec"})])
    second = _ScriptedAdapter(text="should not run")
    _wire(monkeypatch, repo, {"codex": first, "copilot": second})
    monkeypatch.setattr(code_task_tools, "_candidates",
                        lambda agent: ["codex", "copilot"])

    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c3", {"brief": "x", "agent": "auto"}))

    assert first.runs == 1 and second.runs == 0
    assert "status=error" in _text(out)
    task = next(iter(code_task_tools._TASKS.values()))
    assert task.tools_ran == 1 and task.backend == "codex"


def test_code_task_maps_needs_approval_payload(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _ScriptedAdapter(extra={
        "status": "needs_approval",
        "needs_approval": {"tool": "write", "reason": "tier 'code' does not grant write"}})
    _wire(monkeypatch, repo, adapter)
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c4", {"brief": "x", "agent": "codex"}))
    text = _text(out)
    assert "status=needs_approval" in text
    assert "needs approval: write" in text and "No automatic re-run" in text
    task = next(iter(code_task_tools._TASKS.values()))
    assert task.status == "needs_approval"
    assert task.needs_approval["tool"] == "write"


def test_code_task_maps_the_limit_payload(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _ScriptedAdapter(extra={"status": "limit", "limit": "tokens"})
    _wire(monkeypatch, repo, adapter)
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c5", {"brief": "x", "agent": "codex"}))
    assert "status=limit" in _text(out)
    assert "per-task tokens cap" in _text(out)


@pytest.mark.parametrize("name", ["opencode", "codex", "copilot"])
def test_code_task_taints_every_agent(monkeypatch, freeda_home, tmp_path, name):
    repo = _repo(tmp_path)
    adapter = _ScriptedAdapter(tools=("web_fetch",))
    _wire(monkeypatch, repo, {"fake": adapter, name: adapter})
    monkeypatch.setattr(code_task_tools, "_candidates", lambda agent: [name])
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c6", {"brief": "x", "agent": name}))
    assert "tainted" in _text(out)
    assert memory_file_tools._tainted() is True


def test_second_task_on_the_same_tree_is_refused_across_agents(monkeypatch,
                                                               freeda_home, tmp_path):
    repo = _repo(tmp_path)
    slow = _ScriptedAdapter(delay=5.0)
    _wire(monkeypatch, repo, {"codex": slow, "copilot": slow})
    monkeypatch.setattr(code_task_tools, "_candidates", lambda agent: [agent])

    async def scenario():
        with access.use(access.OWNER_LOCAL):
            tool = code_task_tools.CodeTaskTool()
            first = asyncio.create_task(tool.execute(
                "c7", {"brief": "one", "agent": "codex"}))
            for _ in range(100):
                if code_task_tools._ACTIVE:
                    break
                await asyncio.sleep(0.02)
            second = await tool.execute("c8", {"brief": "two", "agent": "copilot"})
            task = code_task_tools._TASKS[
                code_task_tools._ACTIVE[os.path.realpath(str(repo))]]
            task.cancel_requested = True
            await code_task_tools._kill(task)
            return second, await first

    second_out, first_out = asyncio.run(scenario())
    assert second_out.is_error and "already running" in _text(second_out)
    assert "status=cancelled" in _text(first_out)


# --------------------------------------------------------------------------- #
# native-mode eval: real adapters, fake SDKs, a scratch repo
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name,module,cls,result", [
    ("codex", codex_agent, CodexAgent,
     {"session": "t1", "text": "codex: edited note.txt", "model": "gpt-5",
      "usage": {"input_tokens": 4, "output_tokens": 2},
      "context": {"used": 6, "limit": 1000}, "tools": [],
      "error": "", "needs_approval": None, "limit": ""}),
    ("copilot", copilot_agent, CopilotAgent,
     {"session": "s1", "text": "copilot: edited note.txt", "model": "gpt-5",
      "usage": {"input_tokens": 4, "output_tokens": 2}, "cost": 0.0,
      "context": {"used": 6, "limit": 1000}, "tools": [], "title": "",
      "error": "", "needs_approval": None, "limit": ""}),
])
def test_native_eval_fake_backend_in_a_scratch_repo(monkeypatch, freeda_home,
                                                    tmp_path, name, module, cls,
                                                    result):
    repo = _repo(tmp_path)
    fake = _FakeSdkAgent(result)
    _wire(monkeypatch, repo, {})
    monkeypatch.setattr(module, "available", lambda: True)
    monkeypatch.setattr(module, "agent", lambda: fake)
    monkeypatch.setattr(coding_agents, "adapter_for", lambda n, host: cls(host))
    grant = _Grant(allow=("read", "write", "exec"))
    monkeypatch.setattr(code_task_tools, "_task_grant",
                        lambda: (grant, access.OWNER_LOCAL))

    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "eval-1", {"brief": "edit note.txt", "agent": name}))

    text = _text(out)
    assert f"({name}," in text and result["text"] in text
    assert "status=complete" in text
    _prompt, kw = fake.calls[0]
    assert kw["cwd"] == str(repo)
    assert kw["grant"] is grant
    if name == "codex":
        assert kw["sandbox"] == "workspace-write"
        assert kw["approval_policy"] == "on-request"
    else:
        assert kw["max_cost"] == 0.0
    assert (repo / "note.txt").exists()

def test_code_task_runs_in_its_own_internal_conversation(
        monkeypatch, freeda_home, isolated_transcripts, tmp_path):
    """A sub-agent run never links its session into the project's conversation.

    The adapter records the session it ran in at end of turn; the task host
    points that at a task-scoped, hidden conversation so the project session the
    reader is looking at stays clean (and does not appear in the browser).
    """
    from freeda_core import session_model

    repo = _repo(tmp_path)
    adapter = _ScriptedAdapter(text="done")
    seen = {}
    monkeypatch.setattr(code_backend, "folder", lambda: str(repo))
    monkeypatch.setattr(code_backend, "workdir", lambda: str(repo))
    monkeypatch.setattr(code_backend, "backend", lambda: "fake")
    monkeypatch.setattr(code_backend, "settings", lambda: {
        "codex_model": "gpt-5", "copilot_model": "gpt-5"})
    code_task_tools._HOST["client"] = _DummyClient()

    def _capture(name, host):
        seen["host"] = host
        return adapter

    monkeypatch.setattr(coding_agents, "adapter_for", _capture)

    with access.use(access.OWNER_LOCAL):
        asyncio.run(code_task_tools.CodeTaskTool().execute(
            "c1", {"brief": "x", "agent": "codex"}))

    conv = seen["host"]._code_conversation()
    assert conv.startswith("code-task-")
    assert session_model.is_hidden(code_backend.record(conv))
