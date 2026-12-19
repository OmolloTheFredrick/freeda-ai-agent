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

TURN_TIMEOUT = float(os.environ.get("FREEDA_CODEX_TIMEOUT", "3600"))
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
                    name = self._tool_name(item) or kind
                    args = self._tool_args(item)
                    result, error = self._tool_result(_Turn(lambda *_: None, "", str(thread_id)), item)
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
                        self._on_notification(msg["method"], msg.get("params") or {})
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
                self._finish(turn, "Codex exited unexpectedly" + (f": {tail}" if tail else ""))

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
            self._cancel_pending()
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
            name = self._tool_name(item)
            if name:
                call = str(item.get("id"))
                turn.calls[call] = (name, time.monotonic())
                if name not in turn.tools:
                    turn.tools.append(name)
                turn.blocks.append({"type": "tool", "id": call, "name": name,
                                    "args": self._tool_args(item), "result": "",
                                    "error": False, "status": "running"})
                emit("tool_start", {"name": name, "call_id": call, "args": self._tool_args(item), "title": ""})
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
                result, failed = self._tool_result(turn, item)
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
                self._finish(turn, "the per-task token cap was reached")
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
                turn.error_kind = turn.error_kind or self._error_kind(err)
        elif method == "turn/completed":
            t = p.get("turn") or {}
            status = t.get("status")
            if status == "interrupted":
                turn.aborted = True
            elif status == "failed":
                err = t.get("error") or {}
                turn.error = turn.error or str(err.get("message") or "Codex turn failed")
                turn.error_kind = turn.error_kind or self._error_kind(err)
            self._finish(turn)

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

    async def _decide(self, method: str, p: dict) -> tuple[bool, bool]:
        """(approved, remember) for an approval request."""
        turn = self._turns.get(p.get("threadId") or "")
        tool = self._approval_tool(method, p)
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
            if self._grant_denies(turn.grant, tool):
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
        fields, target = self._describe(method, p, turn)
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
        approved, always, _reason = await asyncio.get_running_loop().run_in_executor(None, self._ask, fields)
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
