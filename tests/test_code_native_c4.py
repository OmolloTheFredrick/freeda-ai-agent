"""Phase C4 tests: worktree isolation and the single approved re-run.

Spec §22 C4. Covers:

* ``isolation=worktree`` runs on a throwaway git worktree, leaves the selected
  folder untouched, keeps a worktree that changed and removes a clean one;
* a non-git folder refuses worktree isolation;
* ``needs_approval`` is re-run **at most once**, only with the owner's approval
  and only when the tree is still unchanged, widening just the denied tool;
* no-UI and already-mutated runs do not re-run;
* the adapters approve exactly the tool in ``approved_tools`` and nothing else;
* ``inplace`` (the default) and the flag-0 payloads are unchanged.
"""
from __future__ import annotations

import asyncio
import os
import types

import pytest

from freeda_app.runtime import approvals
from freeda_app.tools import code_task_tools
from freeda_app.runtime import codex_agent
from freeda_app.runtime import copilot_agent
from freeda_app.tools import memory_file_tools
from freeda_core import access, coding_agents
from freeda_core.coding_agents import base

from test_code_native import _repo, _text
from test_code_native_c3 import _Grant, _wire


@pytest.fixture(autouse=True)
def _reset_task_state(monkeypatch):
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    code_task_tools._HOST["client"] = None
    code_task_tools._PARENT["turn"] = None
    memory_file_tools.set_tainted(False)
    monkeypatch.setattr(approvals.BROKER, "_sinks", [])
    yield
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    memory_file_tools.set_tainted(False)


# --------------------------------------------------------------------------- #
# fakes
# --------------------------------------------------------------------------- #
class _FakeAdapter:
    """A scripted adapter that can write into the code task's cwd."""

    def __init__(self, results):
        self.results = list(results)
        self.runs = 0
        self.tasks = []
        self.tasks_seen = []

    async def run(self, task, on_event=None):
        index = self.runs
        self.runs += 1
        self.tasks.append(task)
        self.tasks_seen.append(task.cwd)
        result = self.results[min(index, len(self.results) - 1)]
        if on_event is not None:
            on_event("session", {"session_id": "ses_c4"})
            for kind, payload in result.get("events", []):
                on_event(kind, payload)
        write = result.get("write")
        if write and task.cwd:
            with open(os.path.join(task.cwd, write), "w", encoding="utf-8") as handle:
                handle.write("written\n")
        payload = {
            "id": "ses_c4", "object": "chat.completion", "model": "fake",
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": result.get("text", "done")},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": 1}, "tools_used": list(result.get("tools", [])),
            "route": "fake", "provider": "fake",
        }
        payload.update(result.get("extra", {}))
        return coding_agents.CodeResult(payload, backend=task.agent or "fake")

    def cancel(self):
        return True


def _approve_sink(approve=True):
    """A UI sink that answers every request as soon as it is shown."""
    def sink(payload):
        approvals.BROKER.resolve(payload.get("id", ""), approve)
        return True
    return sink


def _needs(tool="write", reason="tier 'code' does not grant write"):
    return {"status": "needs_approval", "needs_approval": {"tool": tool, "reason": reason}}


# --------------------------------------------------------------------------- #
# worktree isolation
# --------------------------------------------------------------------------- #
def test_worktree_run_keeps_the_folder_untouched_and_reports_the_diff(
        monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "added a file", "write": "note2.txt"}])
    _wire(monkeypatch, repo, adapter)
    try:
        with access.use(access.OWNER_LOCAL):
            out = asyncio.run(code_task_tools.CodeTaskTool().execute(
                "w1", {"brief": "add a file", "agent": "codex", "isolation": "worktree"}))
        text = _text(out)
        task = next(iter(code_task_tools._TASKS.values()))
        # The adapter ran in the worktree, not the real folder.
        assert adapter.tasks_seen[0] != str(repo)
        assert adapter.tasks_seen[0] == task.worktree
        assert os.path.isdir(task.worktree)
        # The real folder is untouched.
        assert not (repo / "note2.txt").exists()
        assert "isolated in a git worktree" in text and task.worktree in text
        assert "note2.txt" in task.worktree_diff
        assert task.worktree_used and task.isolation == "worktree"
    finally:
        task = next(iter(code_task_tools._TASKS.values()))
        if task.worktree:
            code_task_tools._worktree_remove(task.tree, task.worktree, task.worktree_branch)


def test_worktree_run_with_no_changes_is_removed(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "looked around"}])
    _wire(monkeypatch, repo, adapter)
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "w2", {"brief": "explore", "agent": "codex", "isolation": "worktree"}))
    text = _text(out)
    task = next(iter(code_task_tools._TASKS.values()))
    assert task.worktree_used is True
    assert task.worktree == ""          # removed because nothing changed
    assert "no changes were made, so it was removed" in text


def test_worktree_refuses_a_non_git_folder(monkeypatch, freeda_home, tmp_path):
    plain = tmp_path / "not a repo"
    plain.mkdir()
    adapter = _FakeAdapter([{"text": "should not run"}])
    _wire(monkeypatch, plain, adapter)
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "w3", {"brief": "x", "agent": "codex", "isolation": "worktree"}))
    text = _text(out)
    assert "not a git repository" in text
    assert adapter.runs == 0
    assert code_task_tools._ACTIVE == {}


def test_unknown_isolation_is_rejected(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "no"}])
    _wire(monkeypatch, repo, adapter)
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "w4", {"brief": "x", "agent": "codex", "isolation": "sandbox"}))
    assert "unknown isolation" in _text(out)
    assert adapter.runs == 0


def test_inplace_stays_the_default_and_passes_no_cwd(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "done"}])
    _wire(monkeypatch, repo, adapter)
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "w5", {"brief": "x", "agent": "codex"}))
    task = next(iter(code_task_tools._TASKS.values()))
    assert task.isolation == "inplace" and task.worktree_used is False
    assert adapter.tasks_seen == [""]          # adapters fall back to the workdir
    assert "isolated in a git worktree" not in _text(out)


# --------------------------------------------------------------------------- #
# the single approved re-run
# --------------------------------------------------------------------------- #
def test_rerun_after_approval_widens_only_the_denied_tool(monkeypatch, freeda_home,
                                                          tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "blocked", "extra": _needs(tool="write")},
                            {"text": "re-ran and finished"}])
    _wire(monkeypatch, repo, adapter)
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_approve_sink(True)])
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "r1", {"brief": "edit the thing", "agent": "codex"}))
    text = _text(out)
    task = next(iter(code_task_tools._TASKS.values()))
    assert adapter.runs == 2
    assert task.rerun is True and task.approved_tools == ("write",)
    assert task.status == "complete" and "re-ran and finished" in text
    # The re-run got exactly the denied tool — not the whole grant.
    assert adapter.tasks[1].approved_tools == ("write",)
    assert "re-ran once with write allowed" in text


def test_rerun_does_not_happen_without_a_ui(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "blocked", "extra": _needs()}])
    _wire(monkeypatch, repo, adapter)
    monkeypatch.setattr(approvals.BROKER, "_sinks", [])
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "r2", {"brief": "x", "agent": "codex"}))
    task = next(iter(code_task_tools._TASKS.values()))
    assert adapter.runs == 1
    assert task.status == "needs_approval" and task.rerun is False
    assert "No automatic re-run" in _text(out)


def test_rerun_is_declined_when_the_owner_says_no(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "blocked", "extra": _needs()},
                            {"text": "should not run"}])
    _wire(monkeypatch, repo, adapter)
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_approve_sink(False)])
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "r3", {"brief": "x", "agent": "codex"}))
    task = next(iter(code_task_tools._TASKS.values()))
    assert adapter.runs == 1
    assert task.status == "needs_approval" and task.rerun is False


def test_rerun_is_skipped_when_a_mutating_tool_already_ran(monkeypatch, freeda_home,
                                                           tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "blocked",
                             "events": [("tool_start", {"name": "shell"})],
                             "extra": _needs()}])
    _wire(monkeypatch, repo, adapter)
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_approve_sink(True)])
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "r4", {"brief": "x", "agent": "codex"}))
    task = next(iter(code_task_tools._TASKS.values()))
    assert adapter.runs == 1
    assert task.mutated is True and task.rerun is False
    assert task.status == "needs_approval"


def test_rerun_happens_at_most_once(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    # Both the first attempt and the re-run report the same denial.
    adapter = _FakeAdapter([{"text": "blocked", "extra": _needs()},
                            {"text": "still blocked", "extra": _needs()}])
    _wire(monkeypatch, repo, adapter)
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_approve_sink(True)])
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        asyncio.run(code_task_tools.CodeTaskTool().execute(
            "r5", {"brief": "x", "agent": "codex"}))
    task = next(iter(code_task_tools._TASKS.values()))
    assert adapter.runs == 2 and task.rerun is True
    assert task.status == "needs_approval"


# --------------------------------------------------------------------------- #
# adapter-level approved-tool bypass
# --------------------------------------------------------------------------- #
def test_codex_decide_approves_exactly_the_approved_tool():
    agent = codex_agent.CodexCodeAgent()
    turn = codex_agent._Turn(lambda *a, **k: None, "gpt-5", "t1")
    turn.grant = _Grant(allow=("read",))
    turn.approved = {"write"}
    agent._turns["t1"] = turn
    approved, _always = asyncio.run(agent._decide(
        "item/fileChange/requestApproval", {"threadId": "t1"}))
    assert approved is True and turn.denied == {}
    # A tool that is neither approved nor granted is still denied.
    turn2 = codex_agent._Turn(lambda *a, **k: None, "gpt-5", "t2")
    turn2.grant = _Grant(allow=("read",))
    turn2.approved = {"write"}
    agent._turns["t2"] = turn2
    approved, _always = asyncio.run(agent._decide(
        "item/commandExecution/requestApproval", {"threadId": "t2"}))
    assert approved is False and turn2.denied["tool"] == "exec"


def test_copilot_permission_approves_exactly_the_approved_tool():
    agent = copilot_agent.CopilotCodeAgent()
    turn = copilot_agent._Turn(lambda *a, **k: None, "auto")
    turn.grant = _Grant(allow=("read",))
    turn.approved = {"write"}
    agent._turns["s1"] = turn
    req = types.SimpleNamespace(kind="write", intention="edit", file_name="a.py", diff="+x")
    decision = asyncio.run(agent._on_permission(req, {"session_id": "s1"}))
    assert type(decision).__name__ == "PermissionDecisionApproveOnce"
    assert turn.denied == {}
    # A kind outside the approved set is still denied by the narrowed grant.
    turn2 = copilot_agent._Turn(lambda *a, **k: None, "auto")
    turn2.grant = _Grant(allow=("read",))
    turn2.approved = {"write"}
    agent._turns["s2"] = turn2
    req2 = types.SimpleNamespace(kind="shell", intention="run",
                                 full_command_text="ls", commands=[])
    decision = asyncio.run(agent._on_permission(req2, {"session_id": "s2"}))
    assert type(decision).__name__ == "PermissionDecisionReject"
    assert turn2.denied["kind"] == "shell"


def test_copilot_unhandled_kinds_stay_denied_even_if_approved():
    agent = copilot_agent.CopilotCodeAgent()
    turn = copilot_agent._Turn(lambda *a, **k: None, "auto")
    turn.grant = _Grant(allow=("read",))
    turn.approved = {"memory"}
    agent._turns["s3"] = turn
    req = types.SimpleNamespace(kind="memory", intention="remember")
    decision = asyncio.run(agent._on_permission(req, {"session_id": "s3"}))
    assert type(decision).__name__ == "PermissionDecisionReject"


# --------------------------------------------------------------------------- #
# helpers and flag-0 payloads
# --------------------------------------------------------------------------- #
def test_mutation_helper_covers_write_and_shell_tools():
    assert base.tool_mutates("shell") and base.tool_mutates("apply_patch")
    assert base.tool_mutates("write") and base.tool_mutates("edit")
    assert not base.tool_mutates("read") and not base.tool_mutates("web_search")
    assert base.any_mutation(["read", "view_image"]) is False
    assert base.any_mutation(["read", "shell"]) is True


def test_flag_zero_code_task_payload_has_no_new_keys(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter([{"text": "plain"}])
    _wire(monkeypatch, repo, adapter)
    from freeda_core import access
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "z1", {"brief": "x", "agent": "codex"}))
    text = _text(out)
    assert "status=complete" in text
    task = next(iter(code_task_tools._TASKS.values()))
    assert task.approved_tools == () and task.mutated is False and task.rerun is False
    assert task.worktree == "" and task.worktree_used is False
