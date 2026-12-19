"""GitHub Copilot as Freeda's alternative code-mode backend.

One :class:`CopilotCodeAgent` per Freeda process owns one Copilot SDK client
(managed runtime over stdio), running on its own asyncio loop thread. Each
Freeda conversation gets its own Copilot session, created in the selected
project folder and resumed for follow-up turns. SDK events are translated
into the events Freeda's code-mode stream already renders
(``text``/``reasoning``/``tool_start``/``tool_end``/``notice``/``model``),
and tool permissions go through Freeda's approval card instead of being
auto-approved.

Set ``FREEDA_COPILOT_PERMISSIONS=auto`` to approve everything (headless use).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import threading
import time
from typing import Any, Callable, Optional

CLIENT_NAME = "freeda"
TURN_TIMEOUT = float(os.environ.get("FREEDA_COPILOT_TIMEOUT", "3600"))

#: Copilot permission kinds Freeda never grants a code agent (spec 22.4). These
#: let a turn extend its own environment, permissions, hooks or memory, so they
#: are denied explicitly, before any prompt or FREEDA_COPILOT_PERMISSIONS=auto
#: could approve them. The kinds Freeda does handle -- read, write, shell, url
#: and mcp -- keep their existing behaviour.
DEFAULT_DENY_PERMISSIONS = frozenset({
    "custom-tool", "extension-env-access", "extension-management",
    "extension-permission-access", "hook", "memory", "workflow",
})

Emit = Callable[[str, dict], None]


def available() -> bool:
    try:
        import copilot  # noqa: F401
    except Exception:
        return False
    return True


def _clip(value: Any, limit: int = 4000) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str) if value is not None else ""
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit} more chars)"


def _val(obj: Any, name: str, default: Any = None) -> Any:
    value = getattr(obj, name, default)
    return default if value is None else value


def _enum(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _append_turn_block(blocks: list[dict[str, Any]], kind: str, text: str) -> None:
    if not text:
        return
    if blocks and blocks[-1].get("type") == kind:
        blocks[-1]["text"] += text
    else:
        blocks.append({"type": kind, "text": text})


def _grant_denies(grant: Any, kind: str) -> tuple[bool, str]:
    """C3: whether the narrowed grant denies a permission ``kind`` (all 12).

    Returns ``(denied, reason)``. A missing grant means the owner (allow), so
    the pre-C3 behaviour is kept for the flag-0 path.
    """
    if grant is None:
        return False, ""
    from freeda_core.coding_agents.base import grant_allows, permission_tool
    tool = permission_tool(kind)
    if grant_allows(grant, tool):
        return False, ""
    detail = getattr(grant, "denial_reason", None)
    reason = detail(tool) if callable(detail) else ""
    return True, (str(reason) or f"the grant does not allow {tool}")


class _Turn:
    """Per-turn state shared by the event and permission handlers."""

    def __init__(self, emit: Emit, model: str) -> None:
        self.emit = emit
        self.model = model
        self.text: list[str] = []
        self.final = ""
        self.reasoning: list[str] = []
        self.blocks: list[dict[str, Any]] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
        self.cost = 0.0
        self.context: dict[str, int] = {}
        self.tools: list[str] = []
        self.calls: dict[str, tuple[str, float]] = {}
        self.error = ""
        self.done: Optional[asyncio.Future] = None
        self.sent = False
        self.aborted = False
        self.title = ""
        #: C3: the narrowed grant (native code_task only), the per-task cost
        #: cap, the first grant-denied permission and a spent cap.
        self.grant: Any = None
        self.max_cost: float = 0.0
        self.denied: dict[str, Any] = {}
        self.limit: str = ""
        self.session: Any = None
        #: C4: the exact tools the owner approved for a single re-run.
        self.approved: set[str] = set()


class CopilotCodeAgent:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._client: Any = None
        self._starting: Optional[concurrent.futures.Future] = None
        self._sessions: dict[str, Any] = {}          # key -> CopilotSession
        self._turns: dict[str, _Turn] = {}           # session id -> active turn
        self._always: dict[str, set[str]] = {}       # session id -> approved targets
        self._ask_lock = threading.Lock()
        self._models: list[dict[str, Any]] = []
        self._login = ""
        self.last_error = ""

    # -- loop / client lifecycle ----------------------------------------------
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None or not self._loop.is_running():
                loop = asyncio.new_event_loop()
                ready = threading.Event()

                def run() -> None:
                    asyncio.set_event_loop(loop)
                    loop.call_soon(ready.set)
                    loop.run_forever()

                self._thread = threading.Thread(target=run, name="copilot-loop", daemon=True)
                self._thread.start()
                ready.wait(5)
                self._loop = loop
            return self._loop

    def _call(self, coro: Any) -> concurrent.futures.Future:
        return asyncio.run_coroutine_threadsafe(coro, self._ensure_loop())

    def start(self) -> concurrent.futures.Future:
        """Start the client in the background (idempotent)."""
        with self._lock:
            if self._starting is None or (self._starting.done() and self._starting.exception()):
                self._starting = self._call(self._start())
            return self._starting

    async def _start(self) -> Any:
        if self._client is not None:
            return self._client
        from copilot import CopilotClient

        client = CopilotClient(log_level="error")
        await client.start()
        self._client = client
        try:
            auth = await client.get_auth_status()
            self._login = str(_val(auth, "login", "") or "")
        except Exception:
            pass
        await self._refresh_models()
        return client

    async def _client_ready(self) -> Any:
        if self._client is None:
            await asyncio.wrap_future(self.start())
        return self._client

    def history_rows(self, session_id: str) -> list[dict[str, Any]]:
        """Read completed turns, with their original reasoning and tool events."""
        return self._call(self._history_rows(session_id)).result(timeout=90)

    async def _history_rows(self, session_id: str) -> list[dict[str, Any]]:
        client = await self._client_ready()
        session = next((s for s in self._sessions.values()
                        if str(getattr(s, "session_id", "")) == str(session_id)), None)
        owned = session is None
        if session is None:
            session = await client.resume_session(str(session_id), streaming=False)

        def make_turn() -> _Turn:
            blocks: list[dict[str, Any]] = []

            def emit(kind: str, payload: dict) -> None:
                if kind == "notice":
                    blocks.append({"type": "event",
                                   "label": str(payload.get("label") or "Event"),
                                   "detail": str(payload.get("detail") or ""),
                                   "icon": str(payload.get("icon") or "activity"),
                                   "tone": str(payload.get("tone") or "info")})

            turn = _Turn(emit, "")
            turn.blocks = blocks
            return turn

        rows: list[dict[str, Any]] = []
        turn = make_turn()

        def save() -> None:
            text = turn.final or "".join(turn.text)
            if text.strip() or turn.blocks:
                rows.append({"text": text.strip(), "blocks": list(turn.blocks),
                             "model": turn.model})

        try:
            for event in await session.get_events():
                if _enum(getattr(event, "type", "")) == "user.message":
                    save()
                    turn = make_turn()
                self._on_event(turn, event)
            save()
            return rows
        finally:
            if owned:
                try:
                    await session.disconnect()
                except Exception:
                    pass

    def stop(self) -> None:
        """Disconnect sessions and stop the runtime (app shutdown)."""
        with self._lock:
            loop, client = self._loop, self._client
        if loop is None or not loop.is_running():
            return

        async def shutdown() -> None:
            for session in list(self._sessions.values()):
                try:
                    await asyncio.wait_for(session.disconnect(), 3)
                except Exception:
                    pass
            self._sessions.clear()
            if client is not None:
                try:
                    await asyncio.wait_for(client.stop(), 5)
                except Exception:
                    try:
                        await client.force_stop()
                    except Exception:
                        pass
            self._client = None

        try:
            asyncio.run_coroutine_threadsafe(shutdown(), loop).result(10)
        except Exception:
            pass
        loop.call_soon_threadsafe(loop.stop)
        with self._lock:
            self._loop = None
            self._starting = None

    # -- models / status -------------------------------------------------------
    async def _refresh_models(self) -> None:
        try:
            infos = await self._client.list_models()
        except Exception as exc:
            self.last_error = f"list_models failed: {exc}"
            return
        models = []
        for info in infos or []:
            limits = _val(_val(info, "capabilities"), "limits")
            window = _val(limits, "max_context_window_tokens", 0) or 0
            models.append({"id": str(info.id), "name": str(_val(info, "name", info.id)), "context": int(window)})
            if window:
                try:
                    from freeda_app.runtime import context_utils
                    context_utils.CONTEXT_WINDOWS.setdefault("copilot", {})[str(info.id)] = int(window)
                except Exception:
                    pass
        self._models = models

    def models(self, wait: float = 20.0) -> list[dict[str, Any]]:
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
        return model_id or "auto"

    def status(self) -> dict[str, Any]:
        starting = self._starting
        state = "ready" if self._client is not None else "starting" if starting and not starting.done() else \
            "error" if starting and starting.done() and starting.exception() else "idle"
        error = self.last_error
        if state == "error":
            error = f"{type(starting.exception()).__name__}: {starting.exception()}"
        return {"available": available(), "state": state, "login": self._login,
                "error": error, "models": len(self._models)}

    # -- session map -----------------------------------------------------------
    @staticmethod
    def _key(conversation: str, cwd: str) -> str:
        return f"{conversation}|{os.path.realpath(cwd)}"

    def session_for(self, conversation: str, cwd: str) -> str:
        """The Copilot session id stored for a conversation (or "")."""
        from freeda_app.runtime import code_backend
        return code_backend.session_for(conversation, "copilot", cwd)

    async def _session(self, conversation: str, cwd: str, model: str, emit: Emit,
                       preamble: str = "") -> Any:
        key = self._key(conversation, cwd)
        session = self._sessions.get(key)
        if session is not None and not getattr(session, "_destroyed", False):
            return session
        client = await self._client_ready()
        opts = dict(on_permission_request=self._on_permission, working_directory=cwd,
                    streaming=True, client_name=CLIENT_NAME)
        if preamble:
            # Appended to Copilot's own system prompt, so its guardrails stay
            # and the user's first message (and session title) stay clean.
            opts["system_message"] = {"mode": "append", "content": preamble}
        if model and model != "auto":
            opts["model"] = model
        stored = self.session_for(conversation, cwd)
        session = None
        if stored:
            try:
                session = await client.resume_session(stored, **opts)
                emit("notice", {"tone": "info", "icon": "history", "label": "Copilot session resumed",
                                "detail": stored})
            except Exception as exc:
                emit("notice", {"tone": "warn", "icon": "history", "label": "Could not resume Copilot session",
                                "detail": f"{exc} — starting a new one"})
                session = None
        from freeda_app.runtime import code_backend
        if session is None:
            # A fresh session has seen nothing: seed it with the whole
            # conversation via the system prompt, keeping the first user
            # message (and so the session title) clean.
            seed, count, origins = code_backend.handoff(conversation, "copilot", full=True)
            if seed:
                content = "\n\n".join(p for p in (preamble, seed) if p)
                opts["system_message"] = {"mode": "append", "content": content}
            session = await client.create_session(trust_working_directory="session", **opts)
            if seed:
                session._freeda_seeded = True
                emit("notice", code_backend.handoff_notice(count, origins, full=True))
        self._sessions[key] = session
        code_backend.link_session(conversation, "copilot", session.session_id, cwd)
        return session

    # -- turns -----------------------------------------------------------------
    def submit(self, prompt: str, *, cwd: str, conversation: str, model: str = "",
               emit: Optional[Emit] = None, files: Optional[list[str]] = None,
               preamble: str = "", record: str = "", grant: Any = None,
               max_cost: float = 0.0,
               approved_tools: tuple[str, ...] = ()) -> concurrent.futures.Future:
        """Run one turn; returns a future resolving to the result dict.

        ``preamble`` (Freeda's instructions) is appended to Copilot's system
        prompt when the session is created or resumed. Cancelling the future
        aborts the turn. ``grant``/``max_cost`` are the C3 native code_task
        inputs: the narrowed Phase 8a grant is consulted for every permission
        kind, and ``max_cost`` aborts a turn that reports more spend than the
        owner's budget. ``approved_tools`` is the C4 input: the tools the owner
        approved for a single re-run after a denial; they are approved and
        nothing else is widened.
        """
        return self._call(self._run(prompt, cwd, conversation, model, emit or (lambda *_: None),
                                    files or [], preamble, record, grant, max_cost,
                                    approved_tools))

    async def _run(self, prompt: str, cwd: str, conversation: str, model: str,
                   emit: Emit, files: list[str], preamble: str = "",
                   record: str = "", grant: Any = None,
                   max_cost: float = 0.0,
                   approved_tools: tuple[str, ...] = ()) -> dict[str, Any]:
        from freeda_app.runtime import code_backend
        raw_emit = emit
        event_blocks: list[dict[str, Any]] = []
        active_blocks = event_blocks

        def emit(kind: str, payload: dict) -> None:
            if kind == "notice":
                active_blocks.append({"type": "event",
                                      "label": str(payload.get("label") or "Event"),
                                      "detail": str(payload.get("detail") or ""),
                                      "icon": str(payload.get("icon") or "activity"),
                                      "tone": str(payload.get("tone") or "info")})
            raw_emit(kind, payload)

        session = await self._session(conversation, cwd, model, emit, preamble)
        sid = session.session_id
        if model and model != "auto" and model != getattr(session, "_freeda_model", None):
            try:
                await session.set_model(model)
            except Exception as exc:
                emit("notice", {"tone": "warn", "icon": "cpu", "label": "Model switch failed", "detail": str(exc)})
        session._freeda_model = model
        turn = _Turn(emit, model or "auto")
        turn.blocks = event_blocks
        turn.grant = grant
        turn.max_cost = float(max_cost or 0)
        turn.approved = {str(t).strip().lower() for t in (approved_tools or ()) if str(t).strip()}
        turn.session = session
        active_blocks = turn.blocks
        turn.done = asyncio.get_running_loop().create_future()
        self._turns[sid] = turn
        emit("session", {"id": sid, "cwd": cwd})
        emit("model", {"backend": "copilot", "id": turn.model, "name": self.model_name(turn.model)})
        # Turns another backend wrote while this resumed session was idle.
        # A freshly seeded session already has them in its system prompt.
        user_prompt = record or prompt
        if not getattr(session, "_freeda_seeded", False):
            handoff, count, origins = code_backend.handoff(conversation, "copilot")
            if handoff:
                prompt = f"{handoff}\n\n---\n\n{prompt}"
                emit("notice", code_backend.handoff_notice(count, origins, full=False))
        session._freeda_seeded = False
        unsubscribe = session.on(lambda event: self._on_event(turn, event))
        attachments = []
        for path in files:
            if os.path.isdir(path):
                attachments.append({"type": "directory", "path": path})
            elif os.path.isfile(path):
                attachments.append({"type": "file", "path": path})
        try:
            await session.send(prompt, attachments=attachments or None)
            turn.sent = True
            await asyncio.wait_for(asyncio.shield(turn.done), TURN_TIMEOUT)
        except asyncio.CancelledError:
            turn.aborted = True
            self._cancel_pending(sid)
            try:
                await asyncio.wait_for(session.abort(), 5)
            except Exception:
                pass
            raise
        except asyncio.TimeoutError:
            try:
                await asyncio.wait_for(session.abort(), 5)
            except Exception:
                pass
            raise RuntimeError(f"Copilot did not finish within {int(TURN_TIMEOUT)}s")
        finally:
            unsubscribe()
            self._turns.pop(sid, None)
        if turn.error and not (turn.final or turn.text):
            raise RuntimeError(turn.error)
        answer = turn.final or "".join(turn.text)
        code_backend.append_turn(conversation, "copilot", "user", user_prompt)
        code_backend.append_turn(conversation, "copilot", "assistant", answer,
                                 tools=list(turn.tools), model=turn.model or model,
                                 reasoning="".join(turn.reasoning), blocks=turn.blocks)
        code_backend.mark_backend(conversation, "copilot", cwd)
        return {"session": sid, "text": answer, "model": turn.model,
                "usage": dict(turn.usage), "cost": turn.cost, "context": dict(turn.context),
                "tools": list(turn.tools), "title": turn.title, "error": turn.error,
                "needs_approval": dict(turn.denied) if turn.denied else None,
                "limit": turn.limit}

    def _finish(self, turn: _Turn, error: str = "") -> None:
        if error and not turn.error:
            turn.error = error
        if turn.done is not None and not turn.done.done():
            turn.done.set_result(True)

    async def _abort_turn(self, turn: _Turn) -> None:
        """C3: abort the SDK turn behind ``turn`` (used by the cost cap)."""
        session = turn.session
        if session is None:
            return
        try:
            await asyncio.wait_for(session.abort(), 5)
        except Exception:
            pass

    # -- event translation -----------------------------------------------------
    def _on_event(self, turn: _Turn, event: Any) -> None:
        if getattr(event, "agent_id", None):
            return
        kind = _enum(getattr(event, "type", ""))
        d = getattr(event, "data", None)
        emit = turn.emit
        try:
            if kind == "assistant.message_delta":
                if _val(d, "parent_tool_call_id"):
                    return
                chunk = str(_val(d, "delta_content", ""))
                if chunk:
                    turn.text.append(chunk)
                    _append_turn_block(turn.blocks, "text", chunk)
                    emit("text", {"text": chunk})
            elif kind == "assistant.message":
                if _val(d, "parent_tool_call_id"):
                    return
                content = str(_val(d, "content", "") or "")
                streamed = "".join(turn.text)
                if content and not streamed.endswith(content):
                    if streamed and content.startswith(streamed):
                        tail = content[len(streamed):]
                    else:
                        tail = ("\n\n" if streamed else "") + content
                    turn.text.append(tail)
                    _append_turn_block(turn.blocks, "text", tail)
                    emit("text", {"text": tail})
                if content:
                    turn.final = "".join(turn.text)
                if turn.text and not "".join(turn.text).endswith("\n"):
                    turn.text.append("\n\n")
                    _append_turn_block(turn.blocks, "text", "\n\n")
                    emit("text", {"text": "\n\n"})
            elif kind == "assistant.reasoning_delta":
                chunk = str(_val(d, "delta_content", ""))
                if chunk:
                    turn.reasoning.append(chunk)
                    _append_turn_block(turn.blocks, "reasoning", chunk)
                    emit("reasoning", {"text": chunk})
            elif kind == "tool.execution_start":
                if _val(d, "parent_tool_call_id"):
                    return
                call = str(_val(d, "tool_call_id", ""))
                name = str(_val(d, "tool_name", "tool"))
                turn.calls[call] = (name, time.monotonic())
                if name not in turn.tools:
                    turn.tools.append(name)
                turn.blocks.append({"type": "tool", "id": call, "name": name,
                                    "args": _val(d, "arguments", {}) or {},
                                    "result": "", "error": False, "status": "running"})
                emit("tool_start", {"name": name, "call_id": call, "args": _val(d, "arguments", {}) or {},
                                    "title": str(_val(d, "tool_title", "") or "")})
            elif kind == "tool.execution_complete":
                call = str(_val(d, "tool_call_id", ""))
                if call not in turn.calls:
                    return
                name, started = turn.calls.pop(call)
                ok = bool(_val(d, "success", True))
                result = _val(d, "result")
                text = _val(result, "detailed_content") or _val(result, "content") or ""
                if not ok:
                    text = str(_val(_val(d, "error"), "message", "") or text or "tool failed")
                block = next((b for b in reversed(turn.blocks)
                              if b.get("type") == "tool" and b.get("id") == call), None)
                if block:
                    block.update(result=_clip(text), error=not ok,
                                 status="error" if not ok else "completed")
                emit("tool_end", {"name": name, "call_id": call, "result": _clip(text), "error": not ok,
                                  "ms": int((time.monotonic() - started) * 1000)})
            elif kind == "assistant.usage":
                for key in turn.usage:
                    turn.usage[key] += int(_val(d, key, 0) or 0)
                turn.cost += float(_val(d, "cost", 0) or 0)
                model = str(_val(d, "model", "") or "")
                if model and model != turn.model:
                    turn.model = model
                    emit("model", {"backend": "copilot", "id": model,
                                   "name": str(_val(d, "model_display_name", "") or self.model_name(model))})
                if turn.max_cost and not turn.limit and turn.cost > turn.max_cost:
                    # C3: a per-task cost cap. Stop the turn rather than let it
                    # spend past the owner's budget; the result reports the cap.
                    turn.limit = "cost"
                    emit("notice", {"tone": "warn", "icon": "gauge",
                                    "label": "Code task cost cap reached",
                                    "detail": f"${turn.cost:.4f} > cap ${turn.max_cost:.4f}"})
                    self._finish(turn, "the per-task cost cap was reached")
                    loop = getattr(self, "_loop", None)
                    if loop is not None and loop.is_running():
                        asyncio.run_coroutine_threadsafe(self._abort_turn(turn), loop)
            elif kind == "session.usage_info":
                turn.context = {"used": int(_val(d, "current_tokens", 0) or 0),
                                "limit": int(_val(d, "token_limit", 0) or 0),
                                "messages": int(_val(d, "messages_length", 0) or 0)}
            elif kind == "session.model_change":
                new = str(_val(d, "new_model", "") or "")
                if new:
                    turn.model = new
                    emit("model", {"backend": "copilot", "id": new, "name": self.model_name(new)})
            elif kind == "session.title_changed":
                turn.title = str(_val(d, "title", "") or "")
            elif kind == "session.compaction_start":
                emit("notice", {"tone": "info", "icon": "compress", "label": "Compacting context",
                                "detail": f"{_val(d, 'current_tokens', 0)} / {_val(d, 'token_limit', 0)} tokens"})
            elif kind == "session.compaction_complete":
                if _val(d, "success", False):
                    detail = (f"{_val(d, 'pre_compaction_tokens', 0)} → {_val(d, 'post_compaction_tokens', 0)} tokens"
                              f" · {_val(d, 'messages_removed', 0)} messages summarised")
                    emit("notice", {"tone": "ok", "icon": "compress", "label": "Context compacted", "detail": detail})
                else:
                    emit("notice", {"tone": "warn", "icon": "compress", "label": "Compaction failed",
                                    "detail": str(_val(d, "error", "") or "")})
            elif kind == "model.call_failure":
                status = _val(d, "status_code")
                detail = str(_val(d, "error_message", "") or "model call failed")
                emit("notice", {"tone": "warn", "icon": "alert",
                                "label": f"Model call failed{f' (HTTP {status})' if status else ''}"
                                         f"{f' · retry {_val(d, 'retry_attempt')}' if _val(d, 'retry_attempt') else ''}",
                                "detail": detail})
            elif kind == "assistant.turn_retry":
                emit("notice", {"tone": "warn", "icon": "retry", "label": "Retrying turn",
                                "detail": str(_val(d, "reason", "") or "")})
            elif kind == "session.warning":
                emit("notice", {"tone": "warn", "icon": "alert", "label": "Copilot warning",
                                "detail": str(_val(d, "message", "") or "")})
            elif kind == "session.error":
                status = _val(d, "status_code")
                message = str(_val(d, "message", "") or "Copilot session error")
                label = _enum(_val(d, "error_type", "")) or "error"
                text = f"Copilot {label}{f' (HTTP {status})' if status else ''}: {message}"
                if turn.sent:
                    emit("notice", {"tone": "error", "icon": "alert", "label": f"Copilot {label}", "detail": message})
                    self._finish(turn, text)
            elif kind == "abort":
                turn.aborted = True
            elif kind == "session.idle":
                if _enum(_val(d, "mode", "")) == "autopilot" or not turn.sent:
                    return
                if _val(d, "aborted", False):
                    turn.aborted = True
                self._finish(turn)
        except Exception as exc:  # a malformed event must not kill the turn
            print(f"[copilot] event {kind} failed: {exc}", flush=True)

    # -- permissions -----------------------------------------------------------
    @staticmethod
    def _describe(req: Any, grant: Any = None) -> tuple[dict[str, Any], str]:
        """Approval-card fields plus an "always allow" key for the request."""
        kind = _enum(_val(req, "kind", ""))
        intention = str(_val(req, "intention", "") or "")
        meta = [{"label": "Agent", "value": "GitHub Copilot", "icon": "bot"}]
        if kind == "shell":
            command = str(_val(req, "full_command_text", "") or "")
            ids = [str(_val(c, "identifier", "")) for c in (_val(req, "commands", []) or [])]
            fields = dict(title="Copilot wants to run a command", message=intention, code=command,
                          question="Run this command in the project folder?", approve_label="Run")
            target = "shell:" + (",".join(sorted(i for i in ids if i)) or command)
        elif kind == "write":
            name = str(_val(req, "file_name", "") or "")
            fields = dict(title="Copilot wants to edit a file", message=intention or name,
                          code=_clip(_val(req, "diff", "") or _val(req, "new_file_contents", "") or "", 6000),
                          question=f"Allow changes to {os.path.basename(name) or 'this file'}?",
                          approve_label="Allow edit")
            meta.append({"label": "File", "value": name, "icon": "file"})
            target = "write:*"
        elif kind == "read":
            path = str(_val(req, "path", "") or "")
            fields = dict(title="Copilot wants to read a file", message=intention, code=path,
                          question="Allow reading this path?", approve_label="Allow")
            target = "read:" + os.path.dirname(path)
        elif kind == "url":
            url = str(_val(req, "url", "") or "")
            fields = dict(title="Copilot wants to fetch a URL", message=intention, code=url,
                          question="Allow this web request?", approve_label="Allow")
            from urllib.parse import urlsplit
            target = "url:" + (urlsplit(url).hostname or url)
        elif kind == "mcp":
            server = str(_val(req, "server_name", "") or "")
            tool = str(_val(req, "tool_title", "") or _val(req, "tool_name", "") or "")
            fields = dict(title=f"Copilot wants to use {tool or 'an MCP tool'}", message=intention,
                          code=_clip(_val(req, "args", "") or "", 3000),
                          question="Allow this tool call?", approve_label="Allow")
            meta.append({"label": "Server", "value": server, "icon": "plug"})
            target = f"mcp:{server}:{_val(req, 'tool_name', '')}"
        else:
            fields = dict(title=f"Copilot permission: {kind or 'action'}", message=intention,
                          code=_clip({k: v for k, v in getattr(req, "__dict__", {}).items()
                                      if not k.startswith("_")}, 3000),
                          question="Allow this action?", approve_label="Allow")
            target = f"{kind}:*"
        meta.append({"label": "Permission", "value": kind or "action", "icon": "shield"})
        if grant is not None:
            lineage = getattr(grant, "lineage", "") or getattr(grant, "tier", "")
            if lineage:
                meta.append({"label": "chain", "value": str(lineage), "icon": "git-branch"})
        fields.update(meta=meta, deny_label="Deny", options=[{"id": "always", "label": "Always allow"}])
        return fields, target

    def _ask(self, fields: dict[str, Any]) -> tuple[bool, bool, str]:
        from freeda_app.runtime import approvals
        req = approvals.ApprovalRequest(kind="copilot_permission", **fields)
        req.id = f"cp-{int(time.time() * 1000)}-{os.urandom(2).hex()}"
        with self._ask_lock:
            with self._lock:
                self._pending_ids = getattr(self, "_pending_ids", set()) | {req.id}
            try:
                decision = approvals.BROKER.request(req)
            finally:
                with self._lock:
                    self._pending_ids.discard(req.id)
        return bool(decision.approved), decision.option == "always", (decision.reason or "").strip()

    def _cancel_pending(self, _sid: str) -> None:
        try:
            from freeda_app.runtime import approvals
        except Exception:
            return
        for rid in list(getattr(self, "_pending_ids", set())):
            approvals.BROKER.cancel(rid, "the turn was stopped")

    async def _on_permission(self, req: Any, invocation: Any) -> Any:
        from copilot.generated.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject

        kind = _enum(_val(req, "kind", ""))
        sid = str(_val(invocation, "session_id", "") or (invocation.get("session_id") if isinstance(invocation, dict) else "") or "")
        turn = self._turns.get(sid)
        if kind in DEFAULT_DENY_PERMISSIONS:
            # Spec 22.4: these extend the agent's own environment, permissions,
            # hooks or memory. Deny explicitly, before any prompt or auto-approve.
            if turn:
                turn.emit("notice", {"tone": "warn", "icon": "shield", "label": "Permission denied",
                                     "detail": f"{kind} is not granted to a code agent"})
            return PermissionDecisionReject(
                feedback=f"Freeda does not grant the '{kind}' permission to a code agent. "
                         "Continue without it.")
        # C4: a single approved re-run passes exactly the denied permission.
        # Approve it and nothing else — the grant is otherwise still authoritative.
        if turn is not None:
            from freeda_core.coding_agents.base import permission_tool
            if permission_tool(kind).strip().lower() in turn.approved:
                turn.emit("notice", {"tone": "ok", "icon": "shield",
                                     "label": "Code task permission approved for one re-run",
                                     "detail": kind})
                return PermissionDecisionApproveOnce()
        # C3: with a narrowed grant (native code_task) the grant is authoritative
        # for every permission kind, and FREEDA_COPILOT_PERMISSIONS=auto cannot
        # widen it. A denied action is recorded so code_task can report
        # needs_approval instead of silently continuing (C1 default deny).
        if turn is not None and turn.grant is not None:
            denied, reason = _grant_denies(turn.grant, kind)
            if denied:
                from freeda_core.coding_agents.base import permission_tool
                turn.denied = {"kind": kind, "tool": permission_tool(kind), "reason": reason}
                turn.emit("notice", {"tone": "warn", "icon": "shield",
                                     "label": "Code task action denied by policy",
                                     "detail": reason})
                return PermissionDecisionReject(feedback=f"{reason}. Continue without it.")
        if (turn is None or turn.grant is None) and \
                os.environ.get("FREEDA_COPILOT_PERMISSIONS", "").strip().lower() == "auto":
            return PermissionDecisionApproveOnce()
        fields, target = self._describe(req, turn.grant if turn is not None else None)
        allowed = self._always.setdefault(sid, set())
        if target in allowed or f"{kind}:*" in allowed:
            return PermissionDecisionApproveOnce()
        try:
            from freeda_app.runtime import approvals
            has_ui = approvals.BROKER.has_sink()
        except Exception:
            has_ui = False
        if not has_ui:
            # C3: a native code_task run has no owner UI, so an ask it cannot
            # show is denied. Without a grant, keep C1's read auto-approve.
            if turn is None or turn.grant is None:
                if kind in ("read",):
                    return PermissionDecisionApproveOnce()
            return PermissionDecisionReject(feedback="No one is available to approve this action. Continue without it.")
        if turn is not None:
            turn.emit("notice", {"tone": "info", "icon": "shield", "label": "Waiting for your approval",
                                 "detail": fields.get("title", "")})
        approved, always, reason = await asyncio.get_running_loop().run_in_executor(None, self._ask, fields)
        if approved:
            if always:
                allowed.add(target)
            return PermissionDecisionApproveOnce()
        feedback = "The user rejected this action. Do not retry it; continue without it or ask how to proceed."
        if reason and reason not in ("declined", "approved"):
            feedback = f"The user rejected this action: {reason}"
        if turn is not None:
            turn.emit("notice", {"tone": "warn", "icon": "shield", "label": "Permission denied",
                                 "detail": fields.get("title", "")})
        return PermissionDecisionReject(feedback=feedback)


_AGENT: Optional[CopilotCodeAgent] = None
_AGENT_LOCK = threading.Lock()


def agent() -> CopilotCodeAgent:
    global _AGENT
    with _AGENT_LOCK:
        if _AGENT is None:
            _AGENT = CopilotCodeAgent()
        return _AGENT


def shutdown() -> None:
    if _AGENT is not None:
        _AGENT.stop()
