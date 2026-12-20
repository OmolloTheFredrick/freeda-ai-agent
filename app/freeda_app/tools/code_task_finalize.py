"""Finishing a code task: render, ingest, audit and worktree teardown.

Extracted from ``code_task_tools`` — the result render, memory ingestion, the
audit trail and the git-worktree isolation lifecycle. Store and backend
helpers are reached back in the facade; it re-exports these names lazily
(PEP 562) so neither import order can circularly break.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile

from freeda_core import access, audit, codetools
from freeda_app.tools.code_task_tools import BaseTool, CodeTaskTool, ToolResult, _kill
from freeda_app.tools.code_task_state import _ACTIVE, _HOST, _LOCK, _TASKS, TaskRun
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

def _placeholder(brief: str, tree: str, backend: str, call_id: str) -> TaskRun:
    """A TaskRun used only to render the approval request before the real one."""
    return TaskRun(id="pending", brief=brief, tree=tree, backend=backend,
                   tool_call_id=call_id)


def _end_audit(task: TaskRun, principal: Any) -> None:
    audit.record("code_task_end", principal=principal.id,
                 surface=principal.surface, tool="code_task",
                 decision=task.status, backend=task.backend,
                 isolation=task.isolation, tainted=task.tainted,
                 tool_calls=task.tool_calls, limit=task.limit,
                 needs_approval=bool(task.needs_approval),
                 rerun=task.rerun, approved_tools=list(task.approved_tools),
                 worktree=bool(task.worktree_used),
                 seconds=int(task.finished - task.started))


def _parent_session() -> str:
    """The spawning session a code task is parented to (§22.6).

    Prefers the live turn's PyClaw session id; falls back to the principal's
    canonical chat session, so a nested run names a parent whenever one exists.
    """
    client = _HOST.get("client")
    session = (getattr(client, "_current_turn_session", None)
               if client is not None else None)
    sid = str(getattr(session, "session_id", "") or "")
    if sid:
        return sid
    try:
        from freeda_core import session_model

        principal = access.current()
        return str(session_model.chat_session(
            getattr(principal, "id", "") or "owner") or "")
    except Exception:  # noqa: BLE001 - a missing parent is not fatal
        return ""


def _ingest_task(task: TaskRun, principal: Any) -> None:
    """§22 C5: ingest the run into the archive as a hidden sub-agent session.

    Recall can then find what a code task did while the workspace never lists
    it: the session carries ``parent`` (the spawning session), the rows are the
    brief, a redacted tool turn per tool that ran and the outcome, and the whole
    run inherits the task's taint. Best effort: ingestion must never break a turn.
    """
    try:
        from freeda_core import archive
    except Exception:  # noqa: BLE001 - the archive is optional
        return
    if not archive.enabled():
        return
    # The run lands in the *spawning* principal's archive (§11.2/§15.3), hidden
    # under its own session; the audit keeps the derived agent principal id.
    pid = str(getattr(principal, "parent", "") or getattr(principal, "id", "")
              or "owner")
    session = f"code-{task.id}"
    rows: list[dict[str, Any]] = [{
        "role": "user", "source": "user", "content": task.brief or "",
        "ts": task.started, "tainted": task.tainted}]
    for event in task.events:
        name = str(event.get("name") or "")
        if event.get("kind") == "tool_start":
            body = json.dumps(event.get("args") or {}, ensure_ascii=False)
        else:
            body = str(event.get("result") or "")
        rows.append({"role": "tool", "source": f"tool:{name}" if name else "tool",
                     "content": body, "ts": task.started,
                     "tainted": task.tainted})
    rows.append({
        "role": "assistant", "source": "assistant",
        "content": task.result or task.error or f"({task.status})",
        "ts": task.finished or task.started, "tainted": task.tainted})
    try:
        archive.ingest_subagent(pid, session=session, parent=task.parent or "",
                                rows=rows, project=task.tree,
                                title=f"code task {task.id} ({task.backend})")
    except Exception as exc:  # noqa: BLE001 - ingestion must never break a turn
        print(f"[freeda] code-task ingestion skipped: "
              f"{type(exc).__name__}: {exc}", flush=True)


def _finish_task(task: TaskRun, principal: Any) -> None:
    """Close a task: write the audit record, then ingest the run (§22 C5)."""
    _end_audit(task, principal)
    _ingest_task(task, principal)


def _tree_status(tree: str) -> tuple[int, str]:
    try:
        return codetools.ProjectRoot(tree).git(["status", "--short", "--branch"])
    except Exception:  # noqa: BLE001
        return 1, ""


# --------------------------------------------------------------------------- worktree

def _worktree_add(tree: str, task_id: str) -> tuple[str, str]:
    """C4: a fresh git worktree of ``tree`` at HEAD, on a ``freeda/ct-*`` branch.

    Returns ``(path, branch)``. Raises :class:`codetools.JailError` when the
    selected folder is not a git repository, so ``worktree`` isolation refuses
    rather than silently editing the real tree.
    """
    jail = codetools.ProjectRoot(tree)
    code, out = jail.git(["rev-parse", "--is-inside-work-tree"])
    if code != 0 or out.strip().lower() != "true":
        raise codetools.JailError("the selected folder is not a git repository")
    branch = f"freeda/ct-{task_id}"
    base = tempfile.mkdtemp(prefix="freeda-ct-")
    path = os.path.join(base, "tree")
    code, out = jail.git(["worktree", "add", "-b", branch, path, "HEAD"])
    if code != 0:
        shutil.rmtree(base, ignore_errors=True)
        raise codetools.JailError((out or "").strip() or "git worktree add failed")
    return path, branch


def _worktree_state(path: str) -> tuple[str, str]:
    """The worktree's short status and its ``git diff HEAD --stat``."""
    jail = codetools.ProjectRoot(path)
    _, status = jail.git(["status", "--short"])
    _, stat = jail.git(["diff", "HEAD", "--stat"])
    return status.strip(), stat.strip()


def _worktree_remove(tree: str, path: str, branch: str) -> None:
    """Drop a worktree and its branch; the temp parent goes too."""
    base = os.path.dirname(path)
    try:
        jail = codetools.ProjectRoot(tree)
        jail.git(["worktree", "remove", "--force", path])
        jail.git(["branch", "-D", branch])
    except Exception:  # noqa: BLE001 - best effort; the prune below still runs
        pass
    shutil.rmtree(base, ignore_errors=True)


class CodeStatusTool(BaseTool):
    name = "code_status"
    description = (
        "Report the state of Freeda's code tasks: id, backend, working tree, "
        "status, elapsed seconds and whether the result is tainted. Arguments: "
        "optional id (default: every task this process knows)."
    )
    parameters = {
        "type": "object",
        "properties": {"id": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        wanted = str(args.get("id") or "").strip()
        with _LOCK:
            tasks = [t for t in _TASKS.values() if not wanted or t.id == wanted]
        if not tasks:
            return ToolResult.text("no code tasks" if not wanted
                                   else f"no code task {wanted!r}")
        rows = []
        for task in sorted(tasks, key=lambda t: t.started):
            elapsed = (task.finished or time.time()) - (task.started or time.time())
            rows.append(
                f"{task.id}  {task.status:<9} {task.backend:<8} {elapsed:5.0f}s  "
                f"tainted={str(task.tainted).lower()}  tree={task.tree}")
        return ToolResult.text("\n".join(rows))


class CodeCancelTool(BaseTool):
    name = "code_cancel"
    description = (
        "Cancel a running code task: the backend is asked to stop and its "
        "session is interrupted. Arguments: optional id (default: the task "
        "running on the selected project folder)."
    )
    parameters = {
        "type": "object",
        "properties": {"id": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        wanted = str(args.get("id") or "").strip()
        with _LOCK:
            if wanted:
                task = _TASKS.get(wanted)
            else:
                tree = os.path.realpath(codetools.project_root() or "")
                task = _TASKS.get(_ACTIVE.get(tree, ""))
        if task is None or task.status not in ("starting", "running"):
            return ToolResult.text("no running code task to cancel")
        task.cancel_requested = True
        await _kill(task)
        return ToolResult.text(f"asked {task.id} ({task.backend}) to stop")


ALL_TASK_TOOLS: tuple[type[BaseTool], ...] = (
    CodeTaskTool, CodeStatusTool, CodeCancelTool,
)

