"""Codex app-server event translation and permission decisions.

Extracted from ``codex_agent`` — the wire helpers, the ``_Turn`` record, the
notification/event translation and the permission describe/check helpers. The
stateful handlers keep ``self`` as their first parameter name (it is the agent
instance, passed explicitly) so no body needed rewriting. Pure helpers carry
no agent reference at all.
"""
from __future__ import annotations

import asyncio
import glob
import os
import shutil
import time
import json
import threading
from typing import Any, Callable, Optional

Emit = Callable[[str, dict], None]


def binary() -> str:
    """Path to the Codex CLI, or "" when it can't be found."""
    explicit = os.environ.get("FREEDA_CODEX_PATH", "").strip()
    if explicit:
        return explicit if os.path.isfile(explicit) else ""
    found = shutil.which("codex")
    if found:
        return found
    home = os.path.expanduser("~")
    candidates = ["/opt/homebrew/bin/codex", "/usr/local/bin/codex", f"{home}/.local/bin/codex",
                  f"{home}/.npm-global/bin/codex", f"{home}/.bun/bin/codex"]
    candidates += sorted(glob.glob(f"{home}/Library/Application Support/*/Toolchain/mise/installs/codex/*/bin/codex"),
                         reverse=True)
    candidates += sorted(glob.glob(f"{home}/.local/share/mise/installs/codex/*/bin/codex"), reverse=True)
    for path in candidates:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return ""


def available() -> bool:
    return bool(binary())


def _clip(value: Any, limit: int = 4000) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str) if value is not None else ""
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit} more chars)"


def _append_turn_block(blocks: list[dict[str, Any]], kind: str, text: str) -> None:
    if not text:
        return
    if blocks and blocks[-1].get("type") == kind:
        blocks[-1]["text"] += text
    else:
        blocks.append({"type": kind, "text": text})


def _approval_policy() -> str:
    value = os.environ.get("FREEDA_CODEX_APPROVAL", "on-request").strip().lower()
    return value if value in ("untrusted", "on-request", "never") else "on-request"


def _sandbox() -> str:
    value = os.environ.get("FREEDA_CODEX_SANDBOX", "workspace-write").strip().lower()
    return value if value in ("read-only", "workspace-write", "danger-full-access") else "workspace-write"


class _Rotate(Exception):
    """The turn failed on an exhausted account before doing anything."""


class _Turn:
    def __init__(self, emit: Emit, model: str, thread_id: str) -> None:
        self.emit = emit
        self.model = model
        self.thread_id = thread_id
        self.turn_id = ""
        self.text: list[str] = []
        self.reasoning: list[str] = []
        self.blocks: list[dict[str, Any]] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
        self.context: dict[str, int] = {}
        self.tools: list[str] = []
        self.calls: dict[str, tuple[str, float]] = {}
        self.outputs: dict[str, list[str]] = {}
        self.items: dict[str, dict] = {}
        self.streamed: set[str] = set()
        self.reasoning_summaries: set[str] = set()
        self.error = ""
        self.error_kind = ""
        self.aborted = False
        self.done: Optional[asyncio.Future] = None
        #: C3: the narrowed grant (native code_task only) and the per-task caps.
        self.grant: Any = None
        self.max_tokens: int = 0
        #: C3: the first grant-denied approval request, and a spent cap.
        self.denied: dict[str, Any] = {}
        self.limit: str = ""
        #: C4: the exact tools the owner approved for a single re-run.
        self.approved: set[str] = set()


def _finish(self, turn: _Turn, error: str = "") -> None:
    if error and not turn.error:
        turn.error = error
    if turn.done is not None and not turn.done.done():
        turn.done.set_result(True)

# -- notifications ---------------------------------------------------------
@staticmethod
def _tool_name(item: dict) -> str:
    kind = item.get("type")
    if kind == "commandExecution":
        return "shell"
    if kind == "fileChange":
        return "apply_patch"
    if kind == "mcpToolCall":
        return f"{item.get('server', 'mcp')}.{item.get('tool', 'tool')}"
    if kind == "dynamicToolCall":
        return str(item.get("tool") or "tool")
    if kind == "webSearch":
        return "web_search"
    if kind == "imageView":
        return "view_image"
    return ""

@staticmethod
def _tool_args(item: dict) -> dict:
    kind = item.get("type")
    if kind == "commandExecution":
        actions = item.get("commandActions") or []
        command = (actions[0].get("command") if actions and isinstance(actions[0], dict) else "") or item.get("command", "")
        return {"command": command, "cwd": item.get("cwd")}
    if kind == "fileChange":
        return {"files": [c.get("path") for c in item.get("changes") or []]}
    if kind in ("mcpToolCall", "dynamicToolCall"):
        args = item.get("arguments")
        return args if isinstance(args, dict) else {"arguments": args}
    if kind == "webSearch":
        return {"query": item.get("query", "")}
    if kind == "imageView":
        return {"path": item.get("path")}
    return {}

def _tool_result(self, turn: _Turn, item: dict) -> tuple[str, bool]:
    kind = item.get("type")
    if kind == "commandExecution":
        out = item.get("aggregatedOutput") or "".join(turn.outputs.get(item.get("id", ""), []))
        code = item.get("exitCode")
        failed = item.get("status") in ("failed", "declined") or (code not in (None, 0))
        if not out and item.get("status") == "declined":
            out = "declined"
        return _clip(out or (f"exit code {code}" if code else "")), failed
    if kind == "fileChange":
        diffs = "\n".join(f"{(c.get('kind') or {}).get('type', '')} {c.get('path', '')}\n{c.get('diff', '')}"
                          for c in item.get("changes") or [])
        return _clip(diffs, 6000), item.get("status") in ("failed", "declined")
    if kind == "mcpToolCall":
        err = item.get("error")
        if err:
            return _clip((err or {}).get("message") if isinstance(err, dict) else err), True
        res = item.get("result") or {}
        blocks = res.get("content") if isinstance(res, dict) else None
        text = "\n".join(b.get("text", "") for b in blocks or [] if isinstance(b, dict)) or _clip(res)
        return _clip(text), item.get("status") == "failed"
    if kind == "dynamicToolCall":
        text = "\n".join(c.get("text", "") for c in item.get("contentItems") or [] if isinstance(c, dict))
        return _clip(text), item.get("success") is False
    if kind == "webSearch":
        return _clip(item.get("results") or ""), False
    return "", False

def _on_notification(self, method: str, p: dict) -> None:
    if method == "account/rateLimits/updated":
        self._note_limits(p)
        return
    turn = self._turns.get(p.get("threadId") or "")
    if turn is None:
        return
    emit = turn.emit
    if method == "turn/started":
        turn.turn_id = str((p.get("turn") or {}).get("id") or turn.turn_id)
    elif method == "item/agentMessage/delta":
        chunk = str(p.get("delta") or "")
        if chunk:
            turn.streamed.add(str(p.get("itemId")))
            turn.text.append(chunk)
            _append_turn_block(turn.blocks, "text", chunk)
            emit("text", {"text": chunk})
    elif method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
        # Codex's textDelta can contain private reasoning content. Freeda
        # only displays the provider-authored reasoning summary.
        if method == "item/reasoning/textDelta":
            return
        chunk = str(p.get("delta") or "")
        if chunk:
            item_id = str(p.get("itemId"))
            if method == "item/reasoning/summaryTextDelta":
                turn.reasoning_summaries.add(item_id)
            turn.reasoning.append(chunk)
            _append_turn_block(turn.blocks, "reasoning", chunk)
            emit("reasoning", {"text": chunk})
    elif method == "item/reasoning/summaryPartAdded":
        if turn.reasoning and not turn.reasoning[-1].endswith("\n"):
            turn.reasoning.append("\n\n")
            _append_turn_block(turn.blocks, "reasoning", "\n\n")
            emit("reasoning", {"text": "\n\n"})
    elif method == "item/commandExecution/outputDelta":
        turn.outputs.setdefault(str(p.get("itemId")), []).append(str(p.get("delta") or ""))
    elif method == "item/started":
        item = p.get("item") or {}
        turn.items[str(item.get("id"))] = item
        name = _tool_name(item)
        if name:
            call = str(item.get("id"))
            turn.calls[call] = (name, time.monotonic())
            if name not in turn.tools:
                turn.tools.append(name)
            turn.blocks.append({"type": "tool", "id": call, "name": name,
                                "args": _tool_args(item), "result": "",
                                "error": False, "status": "running"})
            emit("tool_start", {"name": name, "call_id": call, "args": _tool_args(item), "title": ""})
    elif method == "item/completed":
        item = p.get("item") or {}
        kind = item.get("type")
        call = str(item.get("id"))
        if kind == "agentMessage":
            text = str(item.get("text") or "")
            streamed = "".join(turn.text)
            if call not in turn.streamed and text:
                tail = ("\n\n" if streamed else "") + text
                turn.text.append(tail)
                _append_turn_block(turn.blocks, "text", tail)
                emit("text", {"text": tail})
            if turn.text and not "".join(turn.text).endswith("\n"):
                turn.text.append("\n\n")
                _append_turn_block(turn.blocks, "text", "\n\n")
                emit("text", {"text": "\n\n"})
        elif kind == "reasoning" and call not in turn.reasoning_summaries:
            pieces = [s for s in (item.get("summary") or []) if s]
            if pieces:
                text = "\n\n".join(pieces)
                turn.reasoning.append(text + "\n\n")
                _append_turn_block(turn.blocks, "reasoning", text + "\n\n")
                emit("reasoning", {"text": text + "\n\n"})
        elif call in turn.calls:
            name, started = turn.calls.pop(call)
            result, failed = _tool_result(self, turn, item)
            block = next((b for b in reversed(turn.blocks)
                          if b.get("type") == "tool" and b.get("id") == call), None)
            if block:
                block.update(result=result, error=failed,
                             status="error" if failed else "completed")
            emit("tool_end", {"name": name, "call_id": call, "result": result, "error": failed,
                              "ms": int((time.monotonic() - started) * 1000)})
        elif kind == "contextCompaction":
            turn.blocks.append({"type": "compaction",
                                "summary": str(item.get("summary") or "Context compacted by Codex."),
                                "meta": "Codex"})
            emit("notice", {"tone": "ok", "icon": "compress", "label": "Context compacted", "detail": ""})
    elif method == "thread/tokenUsage/updated":
        usage = p.get("tokenUsage") or {}
        last = usage.get("last") or {}
        turn.usage["input_tokens"] += int(last.get("inputTokens") or 0)
        turn.usage["output_tokens"] += int(last.get("outputTokens") or 0)
        turn.usage["cache_read_tokens"] += int(last.get("cachedInputTokens") or 0)
        turn.usage["cache_write_tokens"] += int(last.get("cacheWriteInputTokens") or 0)
        turn.context = {"used": int(last.get("totalTokens") or 0),
                        "limit": int(usage.get("modelContextWindow") or 0)}
        if (turn.max_tokens and not turn.limit
                and turn.context["used"] > turn.max_tokens):
            # C3: a per-task token cap. Stop the turn rather than let it
            # spend past the owner's budget; the result reports the cap.
            turn.limit = "tokens"
            turn.emit("notice", {"tone": "warn", "icon": "gauge",
                                 "label": "Code task token cap reached",
                                 "detail": f"{turn.context['used']} tokens > cap {turn.max_tokens}"})
            asyncio.get_running_loop().create_task(self._interrupt(turn))
            _finish(self, turn, "the per-task token cap was reached")
    elif method == "model/rerouted":
        new = str(p.get("toModel") or "")
        if new:
            turn.model = new
            emit("model", {"backend": "codex", "id": new, "name": self.model_name(new)})
    elif method == "warning":
        emit("notice", {"tone": "warn", "icon": "alert", "label": "Codex warning",
                        "detail": str(p.get("message") or "")})
    elif method == "error":
        err = p.get("error") or {}
        message = str(err.get("message") or "Codex error")
        if p.get("willRetry"):
            emit("notice", {"tone": "warn", "icon": "retry", "label": "Retrying turn", "detail": message})
        else:
            emit("notice", {"tone": "error", "icon": "alert", "label": "Codex error", "detail": message})
            turn.error = turn.error or message
            turn.error_kind = turn.error_kind or _error_kind(err)
    elif method == "turn/completed":
        t = p.get("turn") or {}
        status = t.get("status")
        if status == "interrupted":
            turn.aborted = True
        elif status == "failed":
            err = t.get("error") or {}
            turn.error = turn.error or str(err.get("message") or "Codex turn failed")
            turn.error_kind = turn.error_kind or _error_kind(err)
        _finish(self, turn)

@staticmethod
def _error_kind(err: dict) -> str:
    from freeda_app.runtime import codex_accounts
    return codex_accounts.classify(err.get("codexErrorInfo"), str(err.get("message") or ""))

# -- approvals -------------------------------------------------------------
def _ask(self, fields: dict[str, Any]) -> tuple[bool, bool, str]:
    from freeda_app.runtime import approvals
    req = approvals.ApprovalRequest(kind="codex_permission", **fields)
    req.id = f"cx-{int(time.time() * 1000)}-{os.urandom(2).hex()}"
    with self._ask_lock:
        with self._lock:
            self._pending_ids.add(req.id)
        try:
            decision = approvals.BROKER.request(req)
        finally:
            with self._lock:
                self._pending_ids.discard(req.id)
    return bool(decision.approved), decision.option == "always", (decision.reason or "").strip()

def _cancel_pending(self) -> None:
    try:
        from freeda_app.runtime import approvals
    except Exception:
        return
    for rid in list(self._pending_ids):
        approvals.BROKER.cancel(rid, "the turn was stopped")

def _describe(self, method: str, p: dict, turn: Optional[_Turn]) -> tuple[dict[str, Any], str]:
    reason = str(p.get("reason") or "")
    meta = [{"label": "Agent", "value": "OpenAI Codex", "icon": "bot"}]
    if method == "item/commandExecution/requestApproval":
        command = str(p.get("command") or "")
        fields = dict(title="Codex wants to run a command", message=reason, code=command,
                      question="Run this command in the project folder?", approve_label="Run")
        if p.get("cwd"):
            meta.append({"label": "Folder", "value": str(p["cwd"]), "icon": "folder"})
        target = "shell:" + command
    elif method == "item/fileChange/requestApproval":
        item = (turn.items.get(str(p.get("itemId"))) if turn else None) or {}
        changes = item.get("changes") or []
        diff = "\n".join(f"{(c.get('kind') or {}).get('type', '')} {c.get('path', '')}\n{c.get('diff', '')}"
                         for c in changes)
        names = ", ".join(os.path.basename(str(c.get("path"))) for c in changes) or "files"
        fields = dict(title="Codex wants to edit files", message=reason or names, code=_clip(diff, 6000),
                      question=f"Allow changes to {names}?", approve_label="Allow edit")
        if p.get("grantRoot"):
            meta.append({"label": "Folder", "value": str(p["grantRoot"]), "icon": "folder"})
        target = "write:*"
    else:
        fields = dict(title="Codex requests extra permissions", message=reason,
                      code=_clip(p.get("permissions") or {}, 3000),
                      question="Grant these permissions for this turn?", approve_label="Grant")
        target = "perm:" + json.dumps(p.get("permissions") or {}, sort_keys=True)
    meta.append({"label": "Permission", "value": method.split("/")[1], "icon": "shield"})
    if turn is not None and turn.grant is not None:
        lineage = getattr(turn.grant, "lineage", "") or getattr(turn.grant, "tier", "")
        if lineage:
            meta.append({"label": "chain", "value": str(lineage), "icon": "git-branch"})
    fields.update(meta=meta, deny_label="Deny", options=[{"id": "always", "label": "Always allow"}])
    return fields, target

@staticmethod
def _approval_tool(method: str, p: dict) -> str:
    """The Freeda tool name a Codex approval request is judged as."""
    if method == "item/fileChange/requestApproval":
        return "write"
    if method == "item/permissions/requestApproval":
        perms = p.get("permissions") or {}
        keys = {str(k).lower() for k in (perms if isinstance(perms, dict) else {})}
        if any("network" in k or "web" in k or "http" in k for k in keys):
            return "web_fetch"
        if any("mcp" in k for k in keys):
            return "mcp"
    return "exec"

@staticmethod
def _grant_denies(grant: Any, tool: str) -> bool:
    check = getattr(grant, "allows", None)
    if not callable(check):
        return False
    try:
        return not bool(check(tool))
    except Exception:  # noqa: BLE001 - a malformed grant fails closed
        return True

