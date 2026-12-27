"""OpenAI Codex as Freeda's third code-mode backend.

One :class:`CodexCodeAgent` per Freeda process owns one ``codex app-server``
subprocess (JSON-RPC over stdio, newline-delimited), running on its own
asyncio loop thread. Each Freeda conversation gets its own Codex thread in the
selected project folder, resumed for follow-up turns. Codex notifications are
translated into the events Freeda's code-mode stream already renders
(``text``/``reasoning``/``tool_start``/``tool_end``/``notice``/``model``), and
Codex's approval requests go through Freeda's approval card.

Environment:
  FREEDA_CODEX_PATH         path to the ``codex`` binary (else PATH / known spots)
  FREEDA_CODEX_PERMISSIONS  ``auto`` approves everything (headless use)
  FREEDA_CODEX_APPROVAL     Codex approval policy: on-request (default) | untrusted | never
  FREEDA_CODEX_SANDBOX      read-only | workspace-write (default) | danger-full-access

Multiple ChatGPT accounts: with a ``codex_accounts.chain`` in
``~/.freeda/config.json`` (see :mod:`codex_accounts`), each turn runs on the
first alias in the chain that isn't cooling down. An account that is out of
quota (checked when the app-server starts, and from rate-limit updates) or
whose turn fails with a usage-limit/auth error is cooled down, the app-server
restarts on the next alias, and a turn that hadn't run any tools is retried.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import glob
import json
import os
import shutil
import threading
import time
from typing import Any, Callable, Optional

from functools import partial

from freeda_app.runtime.codex_translate import (
    Emit,
    _Rotate,
    _Turn,
    _append_turn_block,
    _approval_policy,
    _approval_tool,
    _ask,
    _cancel_pending,
    _clip,
    _describe,
    _error_kind,
    _finish,
    _grant_denies,
    _on_notification,
    _sandbox,
    _tool_args,
    _tool_name,
    _tool_result,
    available,
    binary,
)

TURN_TIMEOUT = float(os.environ.get("FREEDA_CODEX_TIMEOUT", "3600"))
class CodexCodeAgent:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._start_lock: Optional[asyncio.Lock] = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._turns: dict[str, _Turn] = {}          # thread id -> active turn
        self._loaded: set[str] = set()              # thread ids live in this process
        self._seeded: set[str] = set()
        self._always: set[str] = set()
        self._pending_ids: set[str] = set()
        self._ask_lock = threading.Lock()
        self._models: list[dict[str, Any]] = []
        self._account = ""
        self._alias = ""                            # codex-accounts alias in use ("" = ~/.codex)
        self._home: Optional[str] = None            # CODEX_HOME for that alias
        self._resets_at = 0.0
        self._stderr_tail: list[str] = []
        self.last_error = ""

    # -- loop / process lifecycle ---------------------------------------------
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None or not self._loop.is_running():
                loop = asyncio.new_event_loop()
                ready = threading.Event()

                def run() -> None:
                    asyncio.set_event_loop(loop)
                    loop.call_soon(ready.set)
                    loop.run_forever()

                threading.Thread(target=run, name="codex-loop", daemon=True).start()
                ready.wait(5)
                self._loop = loop
                self._start_lock = None
            return self._loop

    def _call(self, coro: Any) -> concurrent.futures.Future:
        return asyncio.run_coroutine_threadsafe(coro, self._ensure_loop())

    def start(self) -> concurrent.futures.Future:
        return self._call(self._ready())

    async def _ready(self) -> None:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        async with self._start_lock:
            if self._proc is not None and self._proc.returncode is None:
                return
            await self._spawn()

    def history_rows(self, thread_id: str) -> list[dict[str, Any]]:
        """Read persisted Codex turns and restore their original item details."""
        return self._call(self._history_rows(thread_id)).result(timeout=90)

    async def _history_rows(self, thread_id: str) -> list[dict[str, Any]]:
        await self._ready()
        response = await self._request("thread/read", {"threadId": str(thread_id),
                                                        "includeTurns": True})
        thread = (response or {}).get("thread") or {}
        rows: list[dict[str, Any]] = []
        for turn in thread.get("turns") or []:
            blocks: list[dict[str, Any]] = []
            text_parts: list[str] = []
            for item in turn.get("items") or []:
                kind = str(item.get("type") or "") if isinstance(item, dict) else ""
                if kind == "agentMessage":
                    text = str(item.get("text") or "")
                    if text:
                        text_parts.append(text)
                        _append_turn_block(blocks, "text", text)
                elif kind == "reasoning":
                    # Show the provider's explanation summary, never the
                    # private reasoning content carried alongside it.
                    values = item.get("summary") or []
                    text = "\n\n".join(str(value) for value in values if str(value).strip())
                    if text:
                        _append_turn_block(blocks, "reasoning", text)
                elif kind in {"commandExecution", "fileChange", "mcpToolCall",
                              "dynamicToolCall", "webSearch", "imageView"}:
                    name = _tool_name(item) or kind
                    args = _tool_args(item)
                    result, error = _tool_result(self, _Turn(lambda *_: None, "", str(thread_id)), item)
                    blocks.append({"type": "tool", "id": str(item.get("id") or ""),
                                   "name": name, "args": args, "result": result,
                                   "error": bool(error),
                                   "status": "error" if error else "completed"})
                elif kind == "contextCompaction":
                    blocks.append({"type": "event", "label": "Context compacted",
                                   "detail": "Codex compacted the conversation context",
                                   "icon": "compress", "tone": "info"})
                elif kind in {"plan", "subAgentActivity", "collabAgentToolCall"}:
                    detail = str(item.get("text") or item.get("agentPath") or
                                 item.get("prompt") or "").strip()
                    blocks.append({"type": "event", "label": kind,
                                   "detail": detail, "icon": "activity", "tone": "info"})
            error = turn.get("error")
            if error:
                detail = str(error.get("message") or error) if isinstance(error, dict) else str(error)
                blocks.append({"type": "event", "label": "Codex turn failed",
                               "detail": detail, "icon": "alert", "tone": "error"})
            text = "\n\n".join(part.strip() for part in text_parts if part.strip())
            if text.strip() or blocks:
                rows.append({"text": text.strip(), "blocks": blocks,
                             "model": str(thread.get("model") or "")})
        return rows

    async def _spawn(self) -> None:
        path = binary()
        if not path:
            raise RuntimeError("Codex CLI not found: install it (npm i -g @openai/codex) "
                               "or set FREEDA_CODEX_PATH")
        self._loaded.clear()
        self._seeded.clear()
        self._resets_at = 0.0
        env = None
        if self._home:
            env = dict(os.environ, CODEX_HOME=self._home)
        proc = await asyncio.create_subprocess_exec(
            path, "app-server", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=64 * 1024 * 1024, env=env)
        self._proc = proc
        asyncio.get_running_loop().create_task(self._read(proc))
        asyncio.get_running_loop().create_task(self._drain_stderr(proc))
        try:
            info = await self._request("initialize", {"clientInfo": {"name": "freeda", "title": "Freeda",
                                                                      "version": "1"}}, timeout=30, ready=True)
            await self._send({"method": "initialized"})
            self._account = str((info or {}).get("userAgent") or "")
        except Exception:
            await self._kill()
            raise
        try:
            await self._refresh_models()
        except Exception as exc:
            self.last_error = f"model/list failed: {exc}"

    async def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._save_token()

    def _save_token(self) -> None:
        if self._alias and self._home:
            from freeda_app.runtime import codex_accounts
            codex_accounts.save_back(self._alias)

    # -- account rotation ------------------------------------------------------
    async def _switch(self, alias: str, home: Optional[str]) -> None:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        async with self._start_lock:
            await self._kill()
            self._alias, self._home = alias, home
            await self._spawn()

    async def _ensure_account(self, emit: Emit) -> None:
        """Run the app-server on the first usable alias of the rotation chain."""
        from freeda_app.runtime import codex_accounts as ca
        if not ca.enabled():
            if self._alias and not self._turns:
                await self._switch("", None)
            return
        tried: list[str] = []
        while True:
            alias = ca.pick(tuple(tried))
            if alias is None:
                who, until = ca.next_ready()
                when = f"; {who} is ready again {time.strftime('%a %d %b %H:%M', time.localtime(until))}" if who else ""
                raise RuntimeError("Every Codex account in the rotation is out of quota or cooling down" + when)
            home = ca.home_for(alias)
            running = self._proc is not None and self._proc.returncode is None
            if running and (alias, home) == (self._alias, self._home):
                return
            if running and self._turns:
                return  # another conversation is mid-turn; switch on a later turn
            previous = self._alias
            await self._switch(alias, home)
            try:
                limits = await self._request("account/rateLimits/read", {}, timeout=30, ready=True)
            except Exception as exc:
                kind = ca.classify("", str(exc))
                if kind:
                    ca.cooldown(alias, ca.penalty(kind), kind, str(exc))
                    emit("notice", {"tone": "warn", "icon": "user", "label": f"Codex account {alias} unavailable",
                                    "detail": str(exc)})
                    tried.append(alias)
                    continue
                limits = None
            self._save_token()
            ca.note_usage(alias, limits)
            resets = ca.exhausted(limits)
            if resets:
                ca.cooldown(alias, resets, ca.QUOTA, "out of quota")
                emit("notice", {"tone": "warn", "icon": "gauge", "label": f"Codex account {alias} is out of quota",
                                "detail": "resets " + time.strftime("%a %d %b %H:%M", time.localtime(resets))})
                tried.append(alias)
                continue
            if alias != previous:
                emit("notice", {"tone": "info", "icon": "user", "label": f"Codex account: {alias}",
                                "detail": "desktop login (~/.codex)" if home is None else home})
            return

    def _note_limits(self, params: dict) -> None:
        if not self._alias:
            return
        from freeda_app.runtime import codex_accounts as ca
        ca.note_usage(self._alias, params)
        resets = ca.exhausted(params)
        if resets:
            self._resets_at = resets
            ca.cooldown(self._alias, resets, ca.QUOTA, "rate-limit update")

    def stop(self) -> None:
        with self._lock:
            loop = self._loop
        if loop is None or not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._kill(), loop).result(8)
        except Exception:
            pass
        loop.call_soon_threadsafe(loop.stop)
        with self._lock:
            self._loop = None

    async def _drain_stderr(self, proc: Any) -> None:
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    return
                self._stderr_tail = (self._stderr_tail + [line.decode("utf-8", "replace").rstrip()])[-20:]
        except Exception:
            return

    # -- JSON-RPC --------------------------------------------------------------
    async def _send(self, message: dict) -> None:
        proc = self._proc
        if proc is None or proc.returncode is not None or proc.stdin is None:
            raise RuntimeError("Codex is not running")
        proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        await proc.stdin.drain()

    async def _request(self, method: str, params: dict, timeout: float = 60, ready: bool = False) -> Any:
        if not ready:
            await self._ready()
        self._next_id += 1
        rid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self._send({"id": rid, "method": method, "params": params})
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)

    async def _read(self, proc: Any) -> None:
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if "method" in msg and "id" in msg:
                    asyncio.get_running_loop().create_task(self._on_request(msg))
                elif "method" in msg:
                    try:
                        _on_notification(self, msg["method"], msg.get("params") or {})
                    except Exception as exc:  # a malformed event must not kill the reader
                        print(f"[codex] {msg['method']} failed: {exc}", flush=True)
                elif "id" in msg:
                    fut = self._pending.get(msg["id"])
                    if fut is not None and not fut.done():
                        if msg.get("error"):
                            fut.set_exception(RuntimeError(str((msg["error"] or {}).get("message") or msg["error"])))
                        else:
                            fut.set_result(msg.get("result"))
        except Exception as exc:
            self.last_error = str(exc)
        finally:
            if self._proc is proc:
                self._proc = None
            tail = " | ".join(self._stderr_tail[-3:])
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(RuntimeError("Codex exited unexpectedly" + (f": {tail}" if tail else "")))
            for turn in list(self._turns.values()):
                _finish(self, turn, "Codex exited unexpectedly" + (f": {tail}" if tail else ""))

    # -- models / status -------------------------------------------------------
    async def _refresh_models(self) -> None:
        models: list[dict[str, Any]] = []
        cursor = None
        while True:
            res = await self._request("model/list", {"cursor": cursor} if cursor else {}, ready=True)
            for m in (res or {}).get("data") or []:
                if m.get("hidden"):
                    continue
                models.append({"id": str(m.get("model") or m.get("id")), "name": str(m.get("displayName") or m.get("model")),
                               "default": bool(m.get("isDefault"))})
            cursor = (res or {}).get("nextCursor")
            if not cursor:
                break
        self._models = models

    def models(self, wait: float = 25.0) -> list[dict[str, Any]]:
        if not self._models:
            try:
                self.start().result(wait)
            except Exception as exc:
                self.last_error = str(exc)
        return list(self._models)

    def model_name(self, model_id: str) -> str:
        for m in self._models:
            if m["id"] == model_id:
                return m["name"]
        return model_id or "default"

    def status(self) -> dict[str, Any]:
        from freeda_app.runtime import codex_accounts
        running = self._proc is not None and self._proc.returncode is None
        return {"available": available(), "state": "ready" if running else "idle",
                "error": self.last_error, "models": len(self._models), "binary": binary(),
                "account": self._alias, "accounts": codex_accounts.summary()}

    # -- threads ---------------------------------------------------------------
    def _thread_params(self, cwd: str, model: str, sandbox: str = "",
                       approval: str = "") -> dict[str, Any]:
        params: dict[str, Any] = {"cwd": cwd, "approvalPolicy": approval or _approval_policy(),
                                  "sandbox": sandbox or _sandbox()}
        if model and model != "default":
            params["model"] = model
        return params

    async def _thread(self, conversation: str, cwd: str, model: str, emit: Emit,
                      preamble: str, sandbox: str = "", approval: str = "") -> tuple[str, str]:
        """(thread id, model) for the conversation, resuming or creating it."""
        from freeda_app.runtime import code_backend
        stored = code_backend.session_for(conversation, "codex", cwd)
        if stored and stored in self._loaded:
            return stored, model
        if stored:
            try:
                params = self._thread_params(cwd, model, sandbox, approval)
                params["threadId"] = stored
                if preamble:
                    params["developerInstructions"] = preamble
                res = await self._request("thread/resume", params, timeout=60)
                self._loaded.add(stored)
                emit("notice", {"tone": "info", "icon": "history", "label": "Codex thread resumed", "detail": stored})
                return stored, str((res or {}).get("model") or model)
            except Exception as exc:
                emit("notice", {"tone": "warn", "icon": "history", "label": "Could not resume Codex thread",
                                "detail": f"{exc} — starting a new one"})
        params = self._thread_params(cwd, model, sandbox, approval)
        seed, count, origins = code_backend.handoff(conversation, "codex", full=True)
        instructions = "\n\n".join(p for p in (preamble, seed) if p)
        if instructions:
            params["developerInstructions"] = instructions
        res = await self._request("thread/start", params, timeout=60)
        thread_id = str(((res or {}).get("thread") or {}).get("id") or "")
        if not thread_id:
            raise RuntimeError("Codex did not return a thread id")
        self._loaded.add(thread_id)
        if seed:
            self._seeded.add(thread_id)
            emit("notice", code_backend.handoff_notice(count, origins, full=True))
        code_backend.link_session(conversation, "codex", thread_id, cwd)
        return thread_id, str((res or {}).get("model") or model)

    # -- turns -----------------------------------------------------------------
    def submit(self, prompt: str, *, cwd: str, conversation: str, model: str = "",
               emit: Optional[Emit] = None, files: Optional[list[str]] = None,
               preamble: str = "", record: str = "", grant: Any = None,
               sandbox: str = "", approval_policy: str = "",
               max_tokens: int = 0,
               approved_tools: tuple[str, ...] = ()) -> concurrent.futures.Future:
        """Run one turn; cancelling the future interrupts it.

        ``grant``/``sandbox``/``approval_policy``/``max_tokens`` are the C3
        native code_task inputs: a narrowed Phase 8a grant maps to the sandbox
        and approval policy, and ``max_tokens`` interrupts a turn that reports
        more than that many tokens. ``approved_tools`` is the C4 input: the
        tools the owner approved for a single re-run after a denial; they are
        approved and nothing else is widened. With none set the turn is
        unchanged.
        """
        return self._call(self._run(prompt, cwd, conversation, model, emit or (lambda *_: None),
                                    files or [], preamble, record, grant, sandbox,
                                    approval_policy, max_tokens, approved_tools))

    async def _run(self, prompt: str, cwd: str, conversation: str, model: str,
                   emit: Emit, files: list[str], preamble: str,
                   record: str = "", grant: Any = None, sandbox: str = "",
                   approval_policy: str = "", max_tokens: int = 0,
                   approved_tools: tuple[str, ...] = ()) -> dict[str, Any]:
        from freeda_app.runtime import codex_accounts
        raw_emit = emit
        event_blocks: list[dict[str, Any]] = []

        def emit(kind: str, payload: dict) -> None:
            if kind == "notice":
                event_blocks.append({"type": "event",
                                     "label": str(payload.get("label") or "Event"),
                                     "detail": str(payload.get("detail") or ""),
                                     "icon": str(payload.get("icon") or "activity"),
                                     "tone": str(payload.get("tone") or "info")})
            raw_emit(kind, payload)

        attempts = max(1, len(codex_accounts.chain()))
        for attempt in range(attempts):
            await self._ensure_account(emit)
            try:
                return await self._run_once(prompt, cwd, conversation, model, emit, files, preamble,
                                            record, event_blocks, grant, sandbox,
                                            approval_policy, max_tokens, approved_tools)
            except _Rotate as exc:
                if attempt + 1 >= attempts:
                    raise RuntimeError(str(exc)) from None
        raise RuntimeError("Codex account rotation exhausted")

    async def _run_once(self, prompt: str, cwd: str, conversation: str, model: str,
                        emit: Emit, files: list[str], preamble: str,
                        record: str = "", event_blocks: Optional[list[dict[str, Any]]] = None,
                        grant: Any = None, sandbox: str = "", approval_policy: str = "",
                        max_tokens: int = 0,
                        approved_tools: tuple[str, ...] = ()) -> dict[str, Any]:
        from freeda_app.runtime import code_backend
        await self._ready()
        thread_id, used_model = await self._thread(conversation, cwd, model, emit, preamble,
                                                   sandbox, approval_policy)
        turn = _Turn(emit, used_model or model or "default", thread_id)
        turn.blocks = event_blocks if event_blocks is not None else []
        turn.grant = grant
        turn.max_tokens = int(max_tokens or 0)
        turn.approved = {str(t).strip().lower() for t in (approved_tools or ()) if str(t).strip()}
        turn.done = asyncio.get_running_loop().create_future()
        self._turns[thread_id] = turn
        emit("session", {"id": thread_id, "cwd": cwd})
        emit("model", {"backend": "codex", "id": turn.model, "name": self.model_name(turn.model)})
        user_prompt = record or prompt
        if thread_id in self._seeded:
            self._seeded.discard(thread_id)
        else:
            handoff, count, origins = code_backend.handoff(conversation, "codex")
            if handoff:
                prompt = f"{handoff}\n\n---\n\n{prompt}"
                emit("notice", code_backend.handoff_notice(count, origins, full=False))
        content: list[dict[str, Any]] = []
        extra = []
        for path in files:
            if os.path.isfile(path) and path.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
                content.append({"type": "localImage", "path": path})
            elif os.path.exists(path):
                extra.append(path)
        if extra:
            prompt += "\n\nAttached paths:\n" + "\n".join(f"- {p}" for p in extra)
        content.insert(0, {"type": "text", "text": prompt, "text_elements": []})
        params: dict[str, Any] = {"threadId": thread_id, "input": content, "summary": "detailed",
                                  "approvalPolicy": approval_policy or _approval_policy()}
        if model and model != "default":
            params["model"] = model
        try:
            res = await self._request("turn/start", params, timeout=60)
            turn.turn_id = str(((res or {}).get("turn") or {}).get("id") or turn.turn_id)
            await asyncio.wait_for(asyncio.shield(turn.done), TURN_TIMEOUT)
        except asyncio.CancelledError:
            turn.aborted = True
            _cancel_pending(self, )
            await self._interrupt(turn)
            raise
        except asyncio.TimeoutError:
            await self._interrupt(turn)
            raise RuntimeError(f"Codex did not finish within {int(TURN_TIMEOUT)}s")
        finally:
            self._turns.pop(thread_id, None)
            self._save_token()
        answer = "".join(turn.text).strip()
        if turn.error and turn.error_kind and self._alias:
            from freeda_app.runtime import codex_accounts as ca
            alias = self._alias
            ca.cooldown(alias, ca.penalty(turn.error_kind, self._resets_at or None), turn.error_kind, turn.error)
            retry = not answer and not turn.tools
            emit("notice", {"tone": "warn", "icon": "user", "label": f"Codex account {alias} cooled down",
                            "detail": turn.error + (" — retrying on the next account" if retry
                                                    else " — the next turn uses the next account")})
            if retry:
                raise _Rotate(turn.error)
        if turn.error and not answer:
            raise RuntimeError(turn.error)
        code_backend.append_turn(conversation, "codex", "user", user_prompt)
        code_backend.append_turn(conversation, "codex", "assistant", answer, tools=list(turn.tools),
                                 model=turn.model or model, reasoning="".join(turn.reasoning),
                                 blocks=turn.blocks)
        code_backend.mark_backend(conversation, "codex", cwd)
        return {"session": thread_id, "text": answer, "model": turn.model, "usage": dict(turn.usage),
                "context": dict(turn.context), "tools": list(turn.tools), "error": turn.error,
                "needs_approval": dict(turn.denied) if turn.denied else None,
                "limit": turn.limit}

    async def _interrupt(self, turn: _Turn) -> None:
        if not turn.turn_id:
            return
        try:
            await asyncio.wait_for(self._request("turn/interrupt", {"threadId": turn.thread_id,
                                                                    "turnId": turn.turn_id}, ready=True), 5)
        except Exception:
            pass

    async def _decide(self, method: str, p: dict) -> tuple[bool, bool]:
        """(approved, remember) for an approval request."""
        turn = self._turns.get(p.get("threadId") or "")
        tool = _approval_tool(method, p)
        # C4: a single approved re-run passes exactly the denied tool. Approve it
        # and nothing else — the grant is otherwise still authoritative.
        if turn is not None and str(tool).strip().lower() in turn.approved:
            turn.emit("notice", {"tone": "ok", "icon": "shield",
                                 "label": "Code task action approved for one re-run",
                                 "detail": tool})
            return True, False
        # C3: with a narrowed grant (native code_task) the grant is authoritative
        # and FREEDA_CODEX_PERMISSIONS=auto cannot widen it.
        if turn is not None and turn.grant is not None:
            if _grant_denies(turn.grant, tool):
                detail = getattr(turn.grant, "denial_reason", None)
                reason = detail(tool) if callable(detail) else ""
                turn.denied = {"method": method, "tool": tool,
                               "reason": reason or f"the grant does not allow {tool}"}
                turn.emit("notice", {"tone": "warn", "icon": "shield",
                                     "label": "Code task action denied by policy",
                                     "detail": turn.denied["reason"]})
                return False, False
        if os.environ.get("FREEDA_CODEX_PERMISSIONS", "").strip().lower() == "auto":
            return True, False
        fields, target = _describe(self, method, p, turn)
        if target in self._always:
            return True, False
        try:
            from freeda_app.runtime import approvals
            has_ui = approvals.BROKER.has_sink()
        except Exception:
            has_ui = False
        if not has_ui:
            return False, False
        if turn is not None:
            turn.emit("notice", {"tone": "info", "icon": "shield", "label": "Waiting for your approval",
                                 "detail": fields.get("title", "")})
        approved, always, _reason = await asyncio.get_running_loop().run_in_executor(None, partial(_ask, self), fields)
        if approved and always:
            self._always.add(target)
        if not approved and turn is not None:
            turn.emit("notice", {"tone": "warn", "icon": "shield", "label": "Permission denied",
                                 "detail": fields.get("title", "")})
        return approved, always

    async def _on_request(self, msg: dict) -> None:
        rid, method, p = msg["id"], msg["method"], msg.get("params") or {}
        try:
            if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
                approved, always = await self._decide(method, p)
                offered = [d for d in p.get("availableDecisions") or [] if isinstance(d, str)]
                if not approved:
                    decision = "decline"
                elif always and "acceptForSession" in offered:
                    decision = "acceptForSession"
                else:
                    decision = "accept"
                result: Any = {"decision": decision}
            elif method == "item/permissions/requestApproval":
                approved, always = await self._decide(method, p)
                result = {"permissions": p.get("permissions") if approved else {},
                          "scope": "session" if approved and always else "turn"}
            elif method == "mcpServer/elicitation/request":
                result = {"action": "decline"}
            elif method == "item/tool/requestUserInput":
                result = {"answers": {}}
            else:
                await self._send({"id": rid, "error": {"code": -32601, "message": f"unsupported: {method}"}})
                return
            await self._send({"id": rid, "result": result})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[codex] request {method} failed: {exc}", flush=True)
            try:
                await self._send({"id": rid, "error": {"code": -32603, "message": str(exc)}})
            except Exception:
                pass


_AGENT: Optional[CodexCodeAgent] = None
_AGENT_LOCK = threading.Lock()


def agent() -> CodexCodeAgent:
    global _AGENT
    with _AGENT_LOCK:
        if _AGENT is None:
            _AGENT = CodexCodeAgent()
        return _AGENT


def shutdown() -> None:
    if _AGENT is not None:
        _AGENT.stop()
