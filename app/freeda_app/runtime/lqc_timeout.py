"""Timeout tracking, resume queueing and the native-code-turn helpers.
Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import json
import concurrent.futures
import asyncio
import os
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _timeout_for(self, plan: _facade().Route) -> float:
    # Code mode resolves through the OpenCode route even when its selected
    # native backend is Codex or Copilot. Use that backend's own turn limit
    # so this outer guard does not cancel a healthy long-running turn early.
    if plan.name == "code":
        try:
            from freeda_app.runtime import code_backend
            backend = code_backend.backend()
            if backend in {"codex", "copilot"}:
                module = __import__(f"{backend}_agent")
                backend_timeout = float(getattr(module, "TURN_TIMEOUT", _facade().OPENCODE_TIMEOUT))
                # Let the backend finish cancellation/cleanup and surface
                # its own timeout before the outer retry guard fires.
                return max(self.agent_timeout, backend_timeout) + 30.0
        except Exception:  # noqa: BLE001 - fall back to the common guard
            pass
    if plan.provider == "opencode":
        return max(self.agent_timeout, _facade().OPENCODE_TIMEOUT)
    return self.agent_timeout if (plan.engine == "pyclaw" and not plan.lean) else self.timeout


def _code_retries(self, plan: _facade().Route) -> int:
    """How many times a timed-out code turn is continued automatically.

    Code backends keep a session Freeda can pick back up, so a timeout
    continues in that session instead of silently re-running from scratch.
    """
    if plan.name != "code" or _facade().OPENCODE_RETRIES < 1:
        return 0
    try:
        from freeda_app.runtime import code_backend
        return _facade().OPENCODE_RETRIES if code_backend.backend() in {"opencode", "copilot", "codex"} else 0
    except Exception:  # noqa: BLE001 - never fail a turn over the retry policy
        return 0


def _timeout_retries(self, plan: _facade().Route) -> int:
    """Return the common timeout retry budget regardless of mode/provider."""
    if plan.name == "code" and _facade()._code_native():
        # A native code turn may already have applied patches; never re-run
        # it the way a resumable OpenCode session can be picked back up.
        return 0
    return _facade().OPENCODE_RETRIES


def _track_timeout_events(self, on_event):
    """Retain visible streamed text so every route can resume with context."""
    def emit(kind: str, payload: dict[str, Any]) -> None:
        if kind == "text":
            text = str((payload or {}).get("text") or "")
            if text:
                with self._timeout_stream_lock:
                    self._timeout_streamed.append(text)
        if on_event is not None:
            try:
                on_event(kind, payload)
            except Exception:
                pass
    return emit


def _timeout_continuation(resume: dict[str, Any]) -> str:
    original = str(resume.get("prompt") or "").strip()
    partial = str(resume.get("partial") or "").strip()
    parts = [_facade().CODE_CONTINUE]
    if original:
        parts.append("Original user request:\n" + original[-12_000:])
    if partial:
        parts.append("Partial answer already produced:\n" + partial[-12_000:])
    return "\n\n".join(parts)


def _queue_timeout_resume(self, timeout: float, on_event=None) -> None:
    with self._timeout_stream_lock:
        partial = "".join(self._timeout_streamed)
    self._timeout_resume = {
        "provider": self._current_turn_provider,
        "session": self._current_turn_session,
        "prompt": self._current_turn_prompt,
        "partial": partial,
    }
    _facade()._emitter(on_event)(
        "notice", tone="warn", icon="refresh-cw",
        label="Request timed out — continuing",
        detail=f"continuing the same turn after {timeout:.0f}s",
    )


def _queue_resume(self, plan: _facade().Route, timeout: float, on_event=None) -> None:
    """Continue through a backend-native session or the active chat session."""
    provider = self._current_turn_provider
    if plan.name == "code" or (provider is not None and self._is_opencode(provider)):
        with self._timeout_stream_lock:
            self._code_streamed = list(self._timeout_streamed)
        self._queue_code_resume(timeout, on_event)
    else:
        self._queue_timeout_resume(timeout, on_event)


def _is_timeout_failure(self, exc: BaseException) -> bool:
    """True for the outer guard timeout and a backend-reported timeout."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError,
                        concurrent.futures.TimeoutError)):
        return True
    try:
        from freeda_app.runtime import brains
        return brains.classify_error(exc) == "timeout"
    except Exception:  # noqa: BLE001
        return False


def _prime_native_code_tools(self) -> None:
    """Let the native code tools reach this turn (§22 C2).

    ``code_task`` needs the live client to cancel/abort the turn it runs
    inside, and every turn starts untainted so a previous code task's taint
    cannot block this turn's long-term memory writes. With the flag off this
    is a no-op: the flag-0 path never runs a code task, so it must stay
    byte-identical to C1.
    """
    if not _facade()._code_native():
        return
    try:
        from freeda_app.tools import code_task_tools

        code_task_tools.set_client(self)
    except Exception:  # noqa: BLE001 - the tools are optional
        pass
    try:
        from freeda_app.tools import memory_file_tools

        memory_file_tools.set_tainted(False)
    except Exception:  # noqa: BLE001
        pass


def _begin_code_turn(self, plan: _facade().Route) -> None:
    """Forget the last turn's session before a new code request."""
    if plan.name != "code":
        return
    self._code_resume = None
    self._code_session = ""
    self._code_streamed = []
    self._code_blocks = []
    self._code_final = False
    self._code_user_record = ""
    self._code_user_recorded = False
    # Pin the conversation for the whole turn: the retry below re-enters the
    # runner, and another surface adopting a session must not move this
    # turn's reply into a different conversation.
    self._code_turn_conv = self._resolve_code_conversation()


def _code_continuation(resume: dict[str, Any]) -> str:
    """Prompt a persistent backend session to continue an interrupted turn."""
    partial = str(resume.get("partial") or "").strip()
    if partial:
        return _facade().CODE_CONTINUE + "\n\nPartial answer already produced:\n" + partial[-12_000:]
    return _facade().CODE_CONTINUE


def _code_emit(self, emit, kind: str, payload: dict[str, Any]) -> None:
    """Forward code-backend events while retaining text for a timeout retry."""
    if kind == "text":
        text = str(payload.get("text") or "")
        if text:
            self._code_streamed.append(text)
    emit(kind, **payload)


def _queue_code_resume(self, timeout: float, on_event=None) -> None:
    """Line up the automatic continuation of a timed-out code turn.

    The session id and the text streamed so far are handed to the next
    attempt, so it neither restarts the work nor loses what was written.
    """
    self._code_resume = {
        "session": self._code_session,
        "partial": "".join(self._code_streamed),
        "blocks": [dict(block) for block in list(self._code_blocks or [])
                   if isinstance(block, dict)],
        "record": self._code_user_record,
    }
    _facade()._emitter(on_event)(
        "notice", tone="warn", icon="refresh-cw",
        label="Request timed out — continuing",
        detail=f"carried on in the same session after {timeout:.0f}s",
    )


def _streamed_code_result(self) -> dict[str, Any]:
    """The code turn's result, built from the answer already streamed.

    Used when the backend reported its final step ended but the outer
    timeout fired before the runner returned: the answer stands, so the
    turn closes with it instead of being continued and doubled
    (incident 004, ``docs/INCIDENTS.md``).
    """
    with self._timeout_stream_lock:
        answer = "".join(self._code_streamed) or "".join(self._timeout_streamed)
    provider = self._current_turn_provider
    return {
        "id": self._code_session or "",
        "object": "chat.completion",
        "model": getattr(provider, "model", "") or "",
        "choices": [{"index": 0,
                     "message": {"role": "assistant", "content": answer},
                     "finish_reason": "stop"}],
        "usage": {"total_tokens": 0},
        "tools_used": [],
        "route": "opencode",
        "provider": "opencode",
    }

