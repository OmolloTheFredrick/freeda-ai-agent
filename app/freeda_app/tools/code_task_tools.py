"""Phase C2 (§22): the Freeda-owned code-task tools.

Native code mode (``FREEDA_CODE_NATIVE=1``) runs code turns on PyClaw's own
agent loop. The heavy lifting still belongs to a coding backend (OpenCode,
Codex or Copilot), so ``code_task`` starts it as a **sub-agent**: a narrowed
Phase 8a grant, a sub-agent principal, and a short brief rather than the whole
conversation (spec §22, C2; all three backends since C3).

What ``code_task`` enforces (spec §22, C2):

* the working tree is recorded (HEAD + dirty state) before the run, and a second
  task on the same tree is refused while one is running;
* ``isolation=inplace`` (default) edits the selected folder; ``isolation=worktree``
  runs on a throwaway git worktree and refuses a non-git folder (C4);
* the task has its own wall-clock timeout and the result handed back to the
  orchestrator is capped;
* events are streamed through :mod:`live_turn` with ``parent_call_id``,
  ``agent`` and ``child_session`` set;
* on cancellation the adapter is asked to cancel and the child is killed, in a
  ``finally`` block;
* a grant that denies the task asks the owner through the approval broker and
  returns ``needs_approval``; when the owner approves and the tree is still
  unchanged, the task is re-run **once** with only the denied tool allowed (C4);
* a run that used a network/MCP tool marks the result tainted, so it cannot be
  written to long-term memory.

Standard library only (plus PyClaw's ``BaseTool``/``ToolResult``).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, agents as agents_mod, audit, codetools
from freeda_core import policy as policy_mod

#: Names this module contributes to the native code toolset.
CODE_TASK_TOOL_NAMES: tuple[str, ...] = ("code_task", "code_status", "code_cancel")

#: Default wall-clock budget for one code task, and the cap on what it returns.
DEFAULT_TASK_TIMEOUT = 900.0
RESULT_CAP = 20_000

#: Tool names that mean the sub-agent reached the network or an MCP server.
_NETWORK_TOOL_MARKERS = (
    "web", "fetch", "browser", "exa_", "mcp", "search_web", "playwright",
)


def _used_network(tools_used: Any) -> bool:
    for raw in tools_used or ():
        low = str(raw).lower()
        if any(marker in low for marker in _NETWORK_TOOL_MARKERS):
            return True
    return False


# --------------------------------------------------------------------------- grant

def _task_grant() -> tuple[Any, Any]:
    """The narrowed grant and the sub-agent principal for a code task."""
    principal = access.current()
    agent_principal = replace(
        principal, id=f"{principal.id}:code_task",
        name=f"{principal.name} (code task)", kind="agent", parent=principal.id)
    policy = agents_mod.load_policy()
    grant = None
    if policy is not None:
        root = agents_mod.root_grant(policy)
        try:
            grant = agents_mod.spawn(policy, root, "code")
        except agents_mod.SpawnRefused:
            grant = root
    return grant, agent_principal


async def _ask_start(task: _facade().TaskRun, reason: str) -> bool:
    from freeda_app.runtime import approvals

    request = approvals.ApprovalRequest(
        title="Freeda wants to start a code task",
        message=(task.brief[:800] or "(no brief)"),
        kind="approval",
        question="Start this code task?",
        meta=[{"label": "chain", "value": "main.code_task"},
              {"label": "backend", "value": task.backend},
              {"label": "reason", "value": reason[:200]}],
    )
    loop = asyncio.get_running_loop()
    decision = await loop.run_in_executor(
        None, lambda: approvals.BROKER.request(request, timeout=300.0))
    return bool(decision.approved)


async def _ask_rerun(task: _facade().TaskRun, tool: str) -> bool:
    """C4: ask the owner to approve one re-run that allows exactly ``tool``.

    Only asked when a UI is present (a native code-task run has none) and the
    first attempt did not already change the tree. A declined or absent owner
    leaves the task at ``needs_approval``.
    """
    from freeda_app.runtime import approvals

    if not approvals.BROKER.has_sink():
        return False
    reason = str(task.needs_approval.get("reason") or "").strip()
    request = approvals.ApprovalRequest(
        title="Freeda wants to re-run a code task",
        message=(task.brief[:800] or "(no brief)"),
        kind="approval",
        question=f"Re-run once, allowing only `{tool}`?",
        meta=[{"label": "chain", "value": "main.code_task.rerun"},
              {"label": "backend", "value": task.backend},
              {"label": "tool", "value": tool},
              {"label": "denied because", "value": reason[:200]}],
    )
    loop = asyncio.get_running_loop()
    decision = await loop.run_in_executor(
        None, lambda: approvals.BROKER.request(request, timeout=300.0))
    return bool(decision.approved)


# --------------------------------------------------------------------------- agents

def _available(name: str) -> bool:
    """Whether a backend's SDK/binary is importable right now."""
    try:
        if name == "codex":
            from freeda_app.runtime import codex_agent

            return bool(codex_agent.available())
        if name == "copilot":
            from freeda_app.runtime import copilot_agent

            return bool(copilot_agent.available())
        if name == "opencode":
            import shutil

            return bool(shutil.which("opencode"))
    except Exception:  # noqa: BLE001 - a missing backend is simply unavailable
        return False
    return False


def _candidates(agent: str) -> list[str]:
    """The backends to try, in order, for ``agent`` (C3 "auto" pick).

    An explicit name is the only candidate. ``auto`` starts with the backend
    the owner selected (``code_backend.backend()``) and then falls through the
    remaining installed backends in ``BACKENDS`` order, so a quota failure can
    move to the next agent before any tools ran.
    """
    from freeda_core import coding_agents

    key = str(agent or "").strip().lower()
    if key and key != "auto":
        return [key]
    try:
        from freeda_app.runtime import code_backend

        current = str(code_backend.backend() or "opencode").strip().lower()
    except Exception:  # noqa: BLE001
        current = "opencode"
    order = [current] + [n for n in coding_agents.BACKENDS
                        if n != current and _available(n)]
    return order or [current]


def _quota_error(message: str) -> bool:
    """Whether a failed attempt looks like an exhausted quota/usage limit."""
    low = str(message or "").lower()
    return any(marker in low for marker in (
        "http 402", "quota", "usage limit", "rate limit", "rate-limit",
        "insufficient_quota", "exceeded your current quota",
    ))


# --------------------------------------------------------------------------- run

def _provider_for(client: Any, backend: str) -> Any:
    if backend == "opencode":
        try:
            return client._opencode_provider()
        except Exception:  # noqa: BLE001
            return None
    return None


async def _run_adapter(task: _facade().TaskRun, brief: str, timeout: float) -> None:
    from freeda_core import coding_agents

    client = _facade()._client()
    # A code task is an isolated run: its backend session is registered under a
    # task-scoped, hidden conversation, so it can never link into the project's
    # (the stray-session poisoning of decision 0029) nor show in the browser.
    from freeda_app.runtime import code_backend

    conversation = f"code-task-{task.id}"
    code_backend.mark_internal(conversation)
    host = _facade()._TaskHost(client, getattr(client, "_turn_principal", None) or access.current(),
                     conversation=conversation)
    provider = _provider_for(client, task.backend)
    task.adapter = coding_agents.adapter_for(task.backend, host)
    code_task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": brief}], use_tools=True,
        provider=provider, host=host, parent_call_id=task.tool_call_id,
        agent=task.backend, child_session=None, grant=task.grant,
        max_tokens=int(task.max_tokens or 0), max_cost=float(task.max_cost or 0),
        cwd=(task.worktree or ""),
        approved_tools=tuple(task.approved_tools or ()))

    def on_event(kind: str, payload: Any) -> None:
        # The OpenCode adapter reports its session as ``opencode_session`` with a
        # ``session_id``; a plain ``session`` event carries a bare id.
        if isinstance(payload, dict):
            sid = payload.get("session_id") or payload.get("session")
            if sid:
                task.session = str(sid)
        elif kind == "session":
            task.session = str(payload or "")
        if kind == "tool_start":
            # C3: quota fail-over is only allowed *before* any tool ran.
            task.tools_ran += 1
            name = str(payload.get("name") or "") if isinstance(payload, dict) else ""
            # C4: remember that a tool which can change the tree ran, so the
            # single approved re-run is refused (the first attempt may have edited).
            if coding_agents.tool_mutates(name):
                task.mutated = True
            # C5: keep a compact log, ingested as redacted tool turns so recall
            # can find what the task did.
            task.events.append({
                "kind": "tool_start", "name": name,
                "args": payload.get("args") if isinstance(payload, dict) else None})
        elif kind == "tool_end":
            task.events.append({
                "kind": "tool_end",
                "name": str(payload.get("name") or "") if isinstance(payload, dict) else "",
                "result": (str(payload.get("result") or "")
                           if isinstance(payload, dict) else ""),
                "error": (bool(payload.get("error"))
                          if isinstance(payload, dict) else False)})
        _facade()._emit(task, kind, payload)

    runner = asyncio.ensure_future(task.adapter.run(code_task, on_event))
    task.status = "running"
    deadline = time.monotonic() + max(1.0, timeout)
    try:
        while True:
            done, _ = await asyncio.wait({runner}, timeout=0.5)
            if done:
                break
            if task.cancel_requested:
                task.status = "cancelled"
                await _kill(task)
                await _stop(runner)
                return
            if time.monotonic() > deadline:
                task.status = "timeout"
                await _kill(task)
                await _stop(runner)
                return
    except asyncio.CancelledError:
        await _stop(runner)
        raise
    finally:
        if not runner.done():
            await _stop(runner)

    result = runner.result()
    payload = result.payload
    answer = str((payload.get("choices") or [{}])[0]
                 .get("message", {}).get("content") or "")
    tools_used = list(payload.get("tools_used") or [])
    task.session = str(payload.get("id") or task.session or "")
    task.tool_calls = len(tools_used)
    if coding_agents.any_mutation(tools_used):
        # C4: a write/shell tool ran, so the tree may already have changed.
        task.mutated = True
    if _used_network(tools_used):
        task.tainted = True
        _mark_tainted(True)
    task.result = answer.strip()
    # C3: a grant-denied action, or a spent per-task cap, is reported as its own
    # status. C4 may re-run once after the owner approves (see ``_maybe_rerun``).
    if payload.get("needs_approval"):
        task.needs_approval = dict(payload["needs_approval"] or {})
        task.status = "needs_approval"
    elif payload.get("limit"):
        task.limit = str(payload["limit"])
        task.status = "limit"
    else:
        task.status = "complete"


async def _maybe_rerun(task: _facade().TaskRun, brief: str, timeout: float) -> None:
    """C4: the single owner-approved re-run after a policy denial.

    Only runs when the task is at ``needs_approval``, the first attempt did not
    already change the tree, a UI is present and the owner approves. The re-run
    passes exactly the denied tool as ``approved_tools`` — never the whole grant.
    """
    if task.rerun or task.status != "needs_approval" or task.mutated:
        return
    tool = str(task.needs_approval.get("tool") or task.needs_approval.get("kind") or "")
    if not tool:
        return
    if not await _ask_rerun(task, tool):
        return
    task.rerun = True
    task.approved_tools = (tool,)
    task.needs_approval = {}
    task.status = "starting"
    task.error = ""
    _facade()._emit(task, "tool_start", {"name": f"code_task:{task.backend}",
                               "args": {"brief": brief[:200], "rerun": tool}})
    try:
        await _run_adapter(task, brief, timeout)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - report, never crash the turn
        task.status = "error"
        task.error = f"{type(exc).__name__}: {exc}"


async def _stop(runner: asyncio.Future) -> None:
    """Cancel the adapter run and settle it, swallowing every outcome."""
    if not runner.done():
        runner.cancel()
    try:
        await runner
    except BaseException:  # noqa: BLE001 - cancellation is the expected outcome
        pass


def _mark_tainted(value: bool) -> None:
    try:
        from freeda_app.tools import memory_file_tools

        memory_file_tools.set_tainted(value)
    except Exception:  # noqa: BLE001 - taint is best effort
        pass


async def _kill(task: _facade().TaskRun) -> None:
    """Ask the adapter to cancel, then interrupt the server-side session."""
    adapter = task.adapter
    if adapter is not None:
        try:
            adapter.cancel()
        except Exception:  # noqa: BLE001
            pass
    try:
        from freeda_core import opencode_abort

        opencode_abort.interrupt_session(task.session)
    except Exception:  # noqa: BLE001
        pass


def _cap(text: str) -> str:
    if len(text) <= RESULT_CAP:
        return text
    return text[:RESULT_CAP] + f"\n... [result truncated, {len(text) - RESULT_CAP} more chars]"


def _render(task: _facade().TaskRun) -> str:
    parts = [f"code task {task.id} ({task.backend}, isolation={task.isolation}) "
             f"finished with status={task.status}"]
    if task.head:
        parts.append(f"HEAD {task.head[:12]}" + (" (tree was dirty)" if task.dirty else ""))
    if task.worktree_used:
        if task.worktree:
            branch = f" on branch {task.worktree_branch}" if task.worktree_branch else ""
            diff = f"\n{_cap(task.worktree_diff)}" if task.worktree_diff else ""
            parts.append(f"[isolated in a git worktree at {task.worktree}{branch}; the "
                         f"selected folder was not touched. Review and merge it, then run "
                         f"`git worktree remove --force {task.worktree}`.]{diff}")
        else:
            parts.append("[isolated in a git worktree; no changes were made, so it was removed]")
    if task.error:
        parts.append(f"error: {task.error}")
    if task.result:
        parts.append(_cap(task.result))
    else:
        parts.append("(no output)")
    if task.tainted:
        parts.append("[tainted: the run used a network/MCP tool; its output "
                     "will not be written to long-term memory]")
    if task.rerun:
        allowed = ", ".join(task.approved_tools) or "the denied action"
        parts.append(f"[re-ran once with {allowed} allowed for this task only]")
    if task.needs_approval:
        reason = str(task.needs_approval.get("reason") or "").strip()
        tool = str(task.needs_approval.get("tool") or task.needs_approval.get("kind") or "action")
        parts.append(f"[needs approval: {tool}" + (f" — {reason}" if reason else "") +
                     "; nothing was changed. No automatic re-run is done without the "
                     "owner's approval.]")
    if task.limit:
        parts.append(f"[stopped at the per-task {task.limit} cap]")
    return "\n\n".join(parts)


# --------------------------------------------------------------------------- tools

class CodeTaskTool(BaseTool):
    name = "code_task"
    description = (
        "Hand a coding job to a code backend (OpenCode, Codex or Copilot) as a "
        "sub-agent and wait for it. Use this for multi-step work: making a "
        "change, running tests, exploring a repo. Arguments: brief (required, a "
        "self-contained description of the job), optional agent (opencode, "
        "codex, copilot or auto), isolation (inplace or worktree), timeout "
        "(seconds), files (paths to look at), max_tokens / max_cost (optional "
        "per-task caps). Returns the backend's result. When a backend action is "
        "refused by policy, the owner is asked once whether to re-run the task "
        "allowing just that action."
    )
    parameters = {
        "type": "object",
        "properties": {
            "brief": {"type": "string"},
            "agent": {"type": "string"},
            "backend": {"type": "string"},
            "isolation": {"type": "string"},
            "timeout": {"type": "number"},
            "files": {"type": "array", "items": {"type": "string"}},
            "max_tokens": {"type": "integer"},
            "max_cost": {"type": "number"},
        },
        "required": ["brief"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        brief = str(args.get("brief") or "").strip()
        if not brief:
            return ToolResult.text("Error: brief is required.", is_error=True)
        files = [str(f) for f in (args.get("files") or []) if str(f).strip()]
        if files:
            brief += "\n\nFiles to look at:\n" + "\n".join(f"- {f}" for f in files)

        try:
            tree = codetools.project_root()
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"Error: no code backend available: {exc}",
                                   is_error=True)
        if not tree:
            return ToolResult.text("Error: no project folder is selected.",
                                   is_error=True)
        # C3: ``agent`` names the backend; ``auto`` starts with the selected one
        # and falls through the installed backends. ``backend`` stays an alias.
        agent = str(args.get("agent") or args.get("backend") or "auto").strip().lower()
        try:
            candidates = _candidates(agent)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"Error: no code backend available: {exc}",
                                   is_error=True)
        if not candidates:
            return ToolResult.text("Error: no code backend available.",
                                   is_error=True)
        backend = candidates[0]
        real_tree = os.path.realpath(tree)
        timeout = float(args.get("timeout") or DEFAULT_TASK_TIMEOUT)
        max_tokens = int(args.get("max_tokens") or 0)
        max_cost = float(args.get("max_cost") or 0)
        # C4: ``inplace`` edits the selected folder (the C2/C3 default);
        # ``worktree`` runs on a throwaway git worktree so the real tree is
        # untouched. The default keeps C3 behaviour and the flag-0 path.
        isolation = str(args.get("isolation") or "inplace").strip().lower()
        if isolation not in ("inplace", "worktree"):
            return ToolResult.text(
                f"Error: unknown isolation {isolation!r}; use 'inplace' or 'worktree'.",
                is_error=True)

        grant, principal = _task_grant()
        decision = policy_mod.decide(
            "code_task", mode="code", principal=principal,
            config=access.load_config(), agent=grant)
        audit.record(
            "code_task_start", principal=principal.id, surface=principal.surface,
            tool="code_task", gate=decision.gate,
            decision="allow" if decision.allowed else "deny",
            backend=backend, agent=agent, isolation=isolation, timeout=int(timeout))
        if not decision.allowed:
            if not await _ask_start(_facade()._placeholder(brief, real_tree, backend, call_id),
                                    decision.reason):
                audit.record("code_task_denied", principal=principal.id,
                             surface=principal.surface, tool="code_task",
                             gate=decision.gate, decision="deny")
                return ToolResult.text(f"needs_approval: {decision.reason}")

        with _facade()._LOCK:
            running = _facade()._ACTIVE.get(real_tree)
            if running and _facade()._TASKS.get(running, _facade().TaskRun("", "", "", "")).status in (
                    "starting", "running"):
                return ToolResult.text(
                    f"Error: another code task ({running}) is already running on "
                    "this working tree; wait for it or cancel it first.",
                    is_error=True)
            task = _facade().TaskRun(id=f"ct-{uuid.uuid4().hex[:8]}", brief=brief,
                           tree=real_tree, backend=backend, tool_call_id=call_id,
                           started=time.time(), grant=grant, isolation=isolation,
                           max_tokens=max_tokens, max_cost=max_cost,
                           parent=_facade()._parent_session())
            _facade()._TASKS[task.id] = task
            _facade()._ACTIVE[real_tree] = task.id

        code, status_out = _facade()._tree_status(real_tree)
        status_lines = [ln for ln in status_out.splitlines() if ln.strip()]
        if status_lines and status_lines[0].startswith("## "):
            task.head = status_lines[0][3:].split("...")[0].strip()
        task.dirty = "\n".join(status_lines[1:])[:2000]

        if isolation == "worktree":
            try:
                task.worktree, task.worktree_branch = _facade()._worktree_add(real_tree, task.id)
                task.worktree_used = True
                _facade()._emit(task, "notice", {"tone": "info", "icon": "git-branch",
                                       "label": "Isolated in a git worktree",
                                       "detail": task.worktree})
            except Exception as exc:  # noqa: BLE001 - refuse rather than edit in place
                task.status = "error"
                task.error = f"{type(exc).__name__}: {exc}"
                with _facade()._LOCK:
                    _facade()._ACTIVE.pop(real_tree, None)
                    task.finished = time.time()
                _facade()._finish_task(task, principal)
                return ToolResult.text(_render(task))

        try:
            for index, name in enumerate(candidates):
                task.backend = name
                task.status = "starting"
                task.error = ""
                _facade()._emit(task, "tool_start", {"name": f"code_task:{name}",
                                           "args": {"brief": brief[:200]}})
                try:
                    await _run_adapter(task, brief, timeout)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - report, never crash the turn
                    task.status = "error"
                    task.error = f"{type(exc).__name__}: {exc}"
                if task.status in ("complete", "needs_approval", "limit",
                                   "timeout", "cancelled"):
                    break
                nxt = candidates[index + 1] if index + 1 < len(candidates) else ""
                # C3: a quota failure may move to the next agent, but only
                # before any tool ran — never after an edit has begun.
                if not nxt or task.tools_ran or not _quota_error(task.error):
                    break
                _facade()._emit(task, "notice", {"tone": "warn", "icon": "refresh-cw",
                                       "label": f"{name} is out of quota",
                                       "detail": f"moving to {nxt} before any tools ran"})
                task.session = ""
                task.tools_ran = 0
                task.tool_calls = 0
            # C4: at most one re-run, and only if the owner approves it and the
            # first attempt did not already change the tree.
            await _maybe_rerun(task, brief, timeout)
        except asyncio.CancelledError:
            task.status = "cancelled"
            await _kill(task)
            with _facade()._LOCK:
                _facade()._ACTIVE.pop(real_tree, None)
                task.finished = time.time()
            _facade()._finish_task(task, principal)
            raise
        finally:
            with _facade()._LOCK:
                _facade()._ACTIVE.pop(real_tree, None)
                task.finished = task.finished or time.time()
            # C4: capture the worktree diff and drop a clean worktree, so an
            # unchanged run leaves nothing behind.
            if task.worktree_used and task.worktree:
                status, stat = _facade()._worktree_state(task.worktree)
                if status:
                    task.worktree_diff = (status + ("\n" + stat if stat else "")).strip()
                else:
                    _facade()._worktree_remove(real_tree, task.worktree, task.worktree_branch)
                    task.worktree = ""

        _facade()._emit(task, "tool_end", {"name": f"code_task:{task.backend}",
                                 "result": _cap(task.result)[:2000],
                                 "error": task.status != "complete"})
        _facade()._finish_task(task, principal)
        return ToolResult.text(_render(task))



# Re-exported lazily (PEP 562): the leaves reach helpers back in this module,
# so top-level imports here would circularly break a direct leaf import.
_LEAF_NAMES = {'_PARENT': 'freeda_app.tools.code_task_state', '_ACTIVE': 'freeda_app.tools.code_task_state', '_HOST': 'freeda_app.tools.code_task_state', '_LOCK': 'freeda_app.tools.code_task_state', '_TASKS': 'freeda_app.tools.code_task_state', 'TaskRun': 'freeda_app.tools.code_task_state', '_TaskHost': 'freeda_app.tools.code_task_state', '_client': 'freeda_app.tools.code_task_state', '_emit': 'freeda_app.tools.code_task_state', 'set_client': 'freeda_app.tools.code_task_state', 'set_parent_turn': 'freeda_app.tools.code_task_state', 'CodeCancelTool': 'freeda_app.tools.code_task_finalize', 'CodeStatusTool': 'freeda_app.tools.code_task_finalize', '_end_audit': 'freeda_app.tools.code_task_finalize', '_finish_task': 'freeda_app.tools.code_task_finalize', '_ingest_task': 'freeda_app.tools.code_task_finalize', '_parent_session': 'freeda_app.tools.code_task_finalize', '_placeholder': 'freeda_app.tools.code_task_finalize', '_tree_status': 'freeda_app.tools.code_task_finalize', '_worktree_add': 'freeda_app.tools.code_task_finalize', '_worktree_remove': 'freeda_app.tools.code_task_finalize', '_worktree_state': 'freeda_app.tools.code_task_finalize'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module object: internal calls to the leaves'
    re-exported names resolve through the facade so tests that monkeypatch
    them keep working."""
    import sys
    return sys.modules[__name__]
