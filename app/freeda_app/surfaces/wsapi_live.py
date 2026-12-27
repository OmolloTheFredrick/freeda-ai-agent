"""WorkspaceApi live-turn event and recovery methods.
Extracted methods of ``WorkspaceApi``."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _live_event(self, session_id: str, event: dict[str, Any]) -> None:
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if str(data.get("sessionID") or "") != session_id:
        return
    kind = str(event.get("type") or "")
    if kind == "session.step.started":
        message_id = str(data.get("assistantMessageID") or "")
        model = data.get("model")
        model_id = model.get("id") if isinstance(model, dict) else ""
        with self._live_lock:
            if message_id and model_id:
                self._live_models[message_id] = model_id
            self._live_last_error = ""
        self._live_call("liveStep", {"messageID": message_id})
        if _facade()._oc_model(model):
            self._live_call("liveModel", {"last": _facade()._oc_model(model),
                                          "agent": str(data.get("agent") or "")})
    elif kind == "session.execution.started":
        with self._live_lock:
            self._live_last_error = ""
        self._live_call("liveStep", {})
    elif kind == "session.model.selected":
        model = _facade()._oc_model(data.get("model"))
        if model:
            self._live_call("liveModel", {"selected": model})
            prev = _facade()._oc_model_label(data.get("previous"))
            label = _facade()._oc_model_label(data.get("model"))
            if label != prev:
                self._live_call("liveItem", {"kind": "notice", "tone": "info", "icon": "cpu",
                                             "label": f"Model → {label}",
                                             "detail": f"was {prev}" if prev else ""})
    elif kind == "session.agent.selected":
        agent = str(data.get("agent") or "")
        if agent and agent != str(data.get("previous") or ""):
            self._live_call("liveModel", {"agent": agent})
            self._live_call("liveItem", {"kind": "notice", "tone": "info", "icon": "bot",
                                         "label": f"Agent → {agent}", "detail": ""})
    elif kind == "session.compaction.started":
        self._live_call("liveCompaction", {"phase": "start",
                                           "reason": str(data.get("reason") or "")})
    elif kind == "session.compaction.delta":
        delta = str(data.get("text") or "")
        if delta:
            with self._live_lock:
                self._live_compact += delta
            self._live_flush.set()
    elif kind == "session.compaction.ended":
        with self._live_lock:
            self._live_compact = ""
        self._live_call("liveCompaction", {"phase": "end",
                                           "item": _facade()._oc_compaction_item(data, data.get("text"))})
    elif kind == "session.compaction.failed":
        with self._live_lock:
            self._live_compact = ""
        item = _facade()._oc_error_item(data.get("error") or "Context compaction failed")
        if item["kind"] == "error":
            item["title"] = "Context compaction failed"
        self._live_call("liveCompaction", {"phase": "failed", "item": item})
    elif kind == "session.retry.scheduled":
        try:
            attempt = int(data.get("attempt") or 0)
        except (TypeError, ValueError):
            attempt = 0
        wait = 0.0
        try:
            wait = max(0.0, (float(data.get("at") or 0) / 1000.0) - time.time())
        except (TypeError, ValueError):
            pass
        self._live_call("liveRetry", {
            "attempt": attempt,
            "wait": round(wait),
            "message": _facade()._oc_error_text(data.get("error")),
        })
    elif kind == "session.status":
        status = data.get("status") if isinstance(data.get("status"), dict) else {}
        if str(status.get("type") or "") == "retry":
            self._live_call("liveRetry", {
                "attempt": status.get("attempt") or 0,
                "wait": 0,
                "message": _facade()._oc_error_text(status.get("message")),
            })
    elif kind == "session.synthetic":
        notice = _facade()._oc_synthetic_notice(data.get("text"))
        if notice:
            self._live_call("liveItem", notice)
    elif kind == "session.text.started":
        self._live_call("liveTextStart", {"key": self._part_key("text", data)})
    elif kind == "session.text.delta":
        self._queue_delta(self._part_key("text", data),
                          str(data.get("delta") or ""), False)
    elif kind == "session.text.ended":
        self._close_part(self._part_key("text", data),
                         str(data.get("text") or ""), False)
    elif kind == "session.reasoning.started":
        self._live_call("liveReasonStart", {"key": self._part_key("reason", data)})
    elif kind == "session.reasoning.delta":
        self._queue_delta(self._part_key("reason", data),
                          str(data.get("delta") or ""), True)
    elif kind == "session.reasoning.ended":
        self._close_part(self._part_key("reason", data),
                         str(data.get("text") or ""), True)
    elif kind == "session.tool.input.started":
        # The tool's name arrives here; the parsed arguments arrive on
        # ``session.tool.called`` a moment later.
        self._live_call("liveToolStart", {
            "id": str(data.get("id") or ""),
            "name": str(data.get("name") or "tool"),
            "args": {},
        })
    elif kind == "session.tool.called":
        self._live_call("liveToolArgs", {
            "id": str(data.get("id") or ""),
            "args": data.get("input") if isinstance(data.get("input"), dict) else {},
        })
    elif kind == "session.tool.success":
        self._live_call("liveToolEnd", {
            "id": str(data.get("id") or ""),
            "result": self._tool_output(data),
            "error": False,
        })
    elif kind == "session.tool.failed":
        self._live_call("liveToolEnd", {
            "id": str(data.get("id") or ""),
            "result": self._error_text(data.get("error")) or self._tool_output(data),
            "error": True,
        })
    elif kind == "session.step.ended":
        message_id = str(data.get("assistantMessageID") or "")
        with self._live_lock:
            model_id = self._live_models.get(message_id, "")
        label = self._status_label(model_id, data)
        if label:
            self._live_call("liveStatus", {"label": label})
        if isinstance(data.get("tokens"), dict):
            threading.Thread(target=self._live_gauge,
                             args=(session_id, model_id, data["tokens"]),
                             daemon=True).start()
    elif kind in ("session.step.failed", "session.execution.failed"):
        self._live_error(_facade()._oc_error_item(data.get("error") or "The run failed"))
        if kind == "session.execution.failed":
            self._live_call("liveIdle", {})
    elif kind == "session.execution.interrupted":
        reason = str(data.get("reason") or "")
        self._live_error({"kind": "notice", "tone": "warn", "icon": "circle-stop",
                          "label": "Interrupted", "detail": reason})
        self._live_call("liveIdle", {})
    elif kind in ("session.idle", "session.execution.succeeded"):
        self._live_call("liveIdle", {})
    self._live_publish(session_id, kind, data)


def _live_gauge(self, session_id: str, model_id: str, tokens: dict[str, Any]) -> None:
    """Refresh the Context window from a finished OpenCode step."""
    try:
        from freeda_app.runtime import usage_metrics

        info = usage_metrics.opencode_context({"id": model_id}, tokens)
        past = usage_metrics.session_context("opencode", session_id) or {}
        if past.get("session"):
            info["session"] = past["session"]
    except Exception as exc:
        print(f"[workspace] usage gauge: {exc}", flush=True)
        return
    with self._live_lock:
        if self._live_session != session_id:
            return
    self._live_call("setContext", info)
    self._live_call("usageChanged", {})


def _live_error(self, item: dict[str, Any]) -> None:
    """Show an error/notice once, even when a step and its run both fail."""
    key = f"{item.get('kind')}:{item.get('message') or item.get('label')}"
    with self._live_lock:
        if key == self._live_last_error:
            return
        self._live_last_error = key
    self._live_call("liveItem", item)


def _live_session_for(self, session_id: str) -> str:
    try:
        from freeda_app.runtime import code_backend

        return code_backend.conversation_for("opencode", session_id) or str(session_id or "")
    except Exception:
        return str(session_id or "")


def _live_prompt_for_session(self, session_id: str) -> str:
    """Read the newest user prompt for a watched native OpenCode turn."""
    try:
        entry = self._opencode_projects._transcript_entry(session_id, refresh=True)
        for message in reversed(entry.get("messages") or []):
            if not isinstance(message, dict) or str(message.get("type") or "").lower() != "user":
                continue
            text = message.get("text")
            if not isinstance(text, str) or not text.strip():
                meta = message.get("metadata")
                text = meta.get("displayText") if isinstance(meta, dict) else ""
            return str(text or "").strip()
    except Exception as exc:  # noqa: BLE001 - journaling must not disrupt the live view
        print(f"[workspace] could not capture watched turn prompt: {exc}", flush=True)
    return ""


def _live_turn_start(self, session_id: str) -> None:
    with self._live_lock:
        if self._live_turn_id:
            return
        session = self._live_session_for(session_id)
        self._live_turn_session = session
    prompt = self._live_prompt_for_session(session_id)
    try:
        from freeda_app.runtime import live_turn

        turn_id = live_turn.begin(prompt, "desktop", "code", session=session)
    except Exception:
        turn_id = None
    with self._live_lock:
        if turn_id:
            self._live_turn_id = turn_id


def _live_turn_push(self, name: str, payload: dict[str, Any]) -> None:
    with self._live_lock:
        turn_id = self._live_turn_id
    if not turn_id:
        return
    try:
        from freeda_app.runtime import live_turn

        if live_turn.stop_requested(turn_id):
            self._live_abort_local()
        live_turn.event(turn_id, name, payload)
    except Exception:
        pass


def _live_turn_finish(self, status: str = "complete", reply: str = "",
                      error: str = "", note: str = "") -> None:
    with self._live_lock:
        turn_id = self._live_turn_id
        self._live_turn_id = ""
        self._live_turn_tools = {}
    if not turn_id:
        return
    try:
        from freeda_app.runtime import live_turn

        live_turn.finish(turn_id, status, reply=reply, error=error, note=note)
    except Exception:
        pass


def _live_turn_busy(self) -> bool:
    """True while this window still has a turn in flight."""
    with self._lock:
        if self._active:
            return True
    with self._live_lock:
        return bool(self._live_turn_id)


def _assistant_busy() -> bool:
    """True while any in-process assistant turn (including an orb turn) runs.

    ``assistant`` owns one busy flag for the process; the orb and any other
    in-process surface use it without touching this window's ``_active``.
    A restart that only waited on ``_active`` could cut one of those turns.
    """
    try:
        from freeda_app.runtime import assistant

        return bool(getattr(assistant.Z, "b", False))
    except Exception:  # noqa: BLE001 - a missing assistant is not busy
        return False


def _restart_busy(self) -> bool:
    return self._live_turn_busy() or self._assistant_busy()


def finish_live_turns_for_restart(self) -> None:
    """Wait for the running turn, then close any that remain, before re-exec.

    A restart that cuts a turn mid-stream loses it: the reply is never
    written to the conversation log and the window comes back with the run's
    reasoning, tools and events gone (they lived only in the streamed DOM), so
    the turn reads as if it never happened. Wait for the turn to finish and be
    recorded first; a truly stuck turn is only waited out for
    ``RESTART_MAX_WAIT`` seconds, then closed as ``stopped`` so the fresh
    window still starts clean. ``live_turn`` also reconciles any turn whose
    driver has already gone.
    """
    deadline = time.monotonic() + _facade().RESTART_MAX_WAIT if _facade().RESTART_MAX_WAIT > 0 else None
    waited = 0.0
    while self._restart_busy() and (deadline is None or time.monotonic() < deadline):
        time.sleep(_facade()._RESTART_POLL)
        waited += _facade()._RESTART_POLL
        if waited % 30 < _facade()._RESTART_POLL:
            self._log(f"restart waiting: a turn has been active for {waited:.0f}s")
    if self._restart_busy():
        # The cap elapsed with work still running. Closing the turn journal
        # is not the same as stopping the work, so ask this window's own
        # turn to stop first, then give its backend a bounded interval to
        # tear down the process tree before re-exec (incident 009).
        self._log("restart deadline: stopping the active turn before restart")
        self._live_abort_local()
        cleanup_deadline = time.monotonic() + _facade()._RESTART_CLEANUP_WAIT
        while self._restart_busy() and time.monotonic() < cleanup_deadline:
            time.sleep(_facade()._RESTART_POLL)
        if self._restart_busy():
            self._log("restart proceeding with a turn still active after cleanup wait")
    note = "the workspace restarted"
    self._live_turn_finish("stopped", note=note)
    try:
        from freeda_app.runtime import live_turn

        live_turn.finish_all_local("stopped", note=note)
    except Exception:
        pass


def _live_abort_local(self) -> None:
    """Stop this window's own turn when the journal asks for it."""
    try:
        client = self._client()
    except Exception:
        client = None
    abort = getattr(client, "abort", None)
    if callable(abort):
        threading.Thread(target=abort, daemon=True).start()


def _live_publish(self, session_id: str, kind: str, data: dict[str, Any]) -> None:
    """Map an OpenCode stream event to a live_turn journal mutation."""
    try:
        with self._lock:
            if self._active:
                return  # Freeda's own turn: assistant.ask already journals it
        content = kind in (
            "session.text.delta", "session.reasoning.delta",
            "session.tool.input.started", "session.tool.called",
            "session.tool.success", "session.tool.failed", "session.synthetic",
        )
        # A turn opens on its own start signal, or on the first content event
        # if the start did not reach us (a session already mid-run).
        if content or kind in ("session.execution.started", "session.step.started"):
            self._live_turn_start(session_id)
        if kind == "session.text.delta":
            delta = str(data.get("delta") or "")
            if delta:
                self._live_turn_push("text", {"text": delta})
        elif kind == "session.reasoning.delta":
            delta = str(data.get("delta") or "")
            if delta:
                self._live_turn_push("reasoning", {"text": delta})
        elif kind == "session.tool.input.started":
            tool_id = str(data.get("id") or "")
            if tool_id:
                with self._live_lock:
                    self._live_turn_tools[tool_id] = str(data.get("name") or "tool")
        elif kind == "session.tool.called":
            tool_id = str(data.get("id") or "")
            with self._live_lock:
                name = self._live_turn_tools.get(tool_id, "tool")
            args = data.get("input") if isinstance(data.get("input"), dict) else {}
            self._live_turn_push("tool_start", {"name": name, "args": args})
        elif kind in ("session.tool.success", "session.tool.failed"):
            tool_id = str(data.get("id") or "")
            with self._live_lock:
                name = self._live_turn_tools.pop(tool_id, "tool")
            failed = kind == "session.tool.failed"
            result = (self._error_text(data.get("error")) or self._tool_output(data)) \
                if failed else self._tool_output(data)
            self._live_turn_push("tool_end",
                                 {"name": name, "result": result, "error": failed})
        elif kind == "session.synthetic":
            notice = _facade()._oc_synthetic_notice(data.get("text"))
            if notice:
                self._live_turn_push("notice", {"label": notice.get("label") or "",
                                                "detail": notice.get("detail") or ""})
        elif kind in ("session.model.selected", "session.agent.selected"):
            # A model/agent switch reads as a notice in the fold.
            pass
        elif kind in ("session.step.failed", "session.execution.failed"):
            error = self._error_text(data.get("error")) or "The run failed"
            self._live_turn_push("error", {"error": error})
            if kind == "session.execution.failed":
                self._live_turn_finish("error", error=error)
        elif kind == "session.execution.interrupted":
            self._live_turn_finish("stopped")
        elif kind in ("session.idle", "session.execution.succeeded"):
            self._live_turn_finish("complete")
    except Exception:
        pass


def _queue_delta(self, key: str, delta: str, is_reason: bool) -> None:
    if not delta:
        return
    with self._live_lock:
        if key in self._live_closed:
            return
        buffer = self._live_reason if is_reason else self._live_text
        buffer[key] = buffer.get(key, "") + delta
    self._live_flush.set()


def _close_part(self, key: str, text: str, is_reason: bool) -> None:
    with self._live_lock:
        self._live_closed.add(key)
        (self._live_reason if is_reason else self._live_text).pop(key, None)
    method = "liveReasonEnd" if is_reason else "liveTextEnd"
    self._live_call(method, {"key": key, "text": text})


def _live_flusher(self, stop: threading.Event) -> None:
    while not stop.is_set():
        self._live_flush.wait(0.08)
        self._live_flush.clear()
        with self._live_lock:
            text, self._live_text = self._live_text, {}
            reason, self._live_reason = self._live_reason, {}
            compact, self._live_compact = self._live_compact, ""
            closed = set(self._live_closed)
        if compact:
            self._live_call("liveCompaction", {"phase": "delta", "delta": compact})
        for key, delta in text.items():
            if key not in closed:
                self._live_call("liveTextDelta", {"key": key, "delta": delta})
        for key, delta in reason.items():
            if key not in closed:
                self._live_call("liveReasonDelta", {"key": key, "delta": delta})


def _live_call(self, method: str, payload: dict[str, Any]) -> None:
    win = self._window
    if win is None:
        return
    try:
        win.evaluate_js(
            f"window.FreedaBridge && FreedaBridge.{method} && "
            f"FreedaBridge.{method}({json.dumps(payload or {}, default=str)})"
        )
    except Exception:
        pass


def _client(self) -> Any:
    try:
        from freeda_app.runtime import assistant

        return getattr(assistant.Z, "c", None)
    except Exception:
        return None


def list_sessions(self) -> list[dict[str, Any]]:
    """Sidebar rows: every stored transcript, newest first."""
    try:
        from freeda_app.runtime import freeda_sessions as sessions

        rows = sessions.list_sessions()
    except Exception as exc:
        print(f"[workspace] list sessions failed: {exc}", flush=True)
        return []
    active = ""
    client = self._client()
    if client is not None:
        try:
            active = Path(client.active_session_path()).name
        except Exception:
            active = ""
    for row in rows:
        row["active"] = bool(active) and row["name"] == active
    return rows


def delete_session(self, name: str) -> dict[str, Any]:
    """Delete a saved Freeda transcript without disrupting a live turn."""
    with self._lock:
        if self._active:
            return {"ok": False, "error": "Freeda is still working; try again when the turn finishes."}
    try:
        from freeda_app.runtime import freeda_sessions as sessions

        raw_name = str(name or "")
        if Path(raw_name).name != raw_name:
            return {"ok": False, "error": "Invalid session name."}
        path = sessions.session_path(raw_name)
        if not path.is_file():
            return {"ok": False, "error": "That chat session no longer exists."}

        client = self._client()
        if client is not None:
            active_path = str(client.active_session_path() or "")
            if active_path:
                try:
                    is_active = Path(active_path).resolve() == path.resolve()
                except OSError:
                    is_active = Path(active_path).absolute() == path.absolute()
                if is_active and not client.forget_session_file(path):
                    return {
                        "ok": False,
                        "error": "This is Freeda's active chat. Start a new session before deleting it.",
                    }
            client.discard_session_cache(path)

        if not sessions.delete_session(raw_name):
            return {"ok": False, "error": "That chat session no longer exists."}
        return {"ok": True}
    except Exception as exc:
        message = f"Could not delete chat session: {type(exc).__name__}: {exc}"
        print(f"[workspace] {message}", flush=True)
        return {"ok": False, "error": message}


def _restore_failed_chat_activity(data: dict[str, Any]) -> dict[str, Any]:
    """Rebuild missing failed-turn activity from its durable live journal."""
    session = str(data.get("id") or "")
    items = data.get("items")
    if not session or not isinstance(items, list):
        return data
    try:
        from freeda_app.runtime import live_turn

        snapshots = live_turn.session_history(None, session)
    except Exception:  # noqa: BLE001 - history remains readable without the journal
        return data
    by_prompt: dict[str, list[dict[str, Any]]] = {}

    def prompt_key(value: Any) -> str:
        text = str(value or "")
        try:
            from freeda_core import inject
            text = inject.request(text)
        except Exception:
            pass
        try:
            from freeda_app.runtime import attachments
            text, _files = attachments.split(text)
        except Exception:
            pass
        return " ".join(text.split()).casefold()

    for snapshot in snapshots:
        key = prompt_key(snapshot.get("prompt"))
        if key:
            by_prompt.setdefault(key, []).append(snapshot)
    rebuilt: list[dict[str, Any]] = []
    index = 0
    while index < len(items):
        user = items[index]
        rebuilt.append(user)
        if user.get("kind") != "user":
            index += 1
            continue
        key = prompt_key(user.get("text"))
        matches = by_prompt.get(key) or []
        end = next((pos for pos in range(index + 1, len(items))
                    if items[pos].get("kind") == "user"), len(items))
        if matches:
            snapshot = matches.pop(0)
            status = str(snapshot.get("status") or "active")
            if status in {"error", "stopped"}:
                for block in snapshot.get("blocks") or []:
                    if not isinstance(block, dict):
                        continue
                    kind = str(block.get("kind") or "")
                    text = str(block.get("text") or "")
                    if kind == "reasoning" and text.strip():
                        rebuilt.append({"kind": "reasoning", "text": text})
                    elif kind == "text" and text.strip():
                        rebuilt.append({"kind": "narration", "text": text, "label": "Narration"})
                    elif kind == "tool":
                        rebuilt.append({"kind": "tool", "id": str(block.get("id") or ""),
                                        "name": str(block.get("name") or "tool"),
                                        "args": block.get("args") or {},
                                        "result": str(block.get("result") or ""),
                                        "error": bool(block.get("error"))})
                    elif kind:
                        rebuilt.append({"kind": "event", "label": str(block.get("name") or kind),
                                        "detail": text})
                rebuilt.append({"kind": "error", "message": str(snapshot.get("error") or
                                                                  f"The turn was {status}.")})
                index = end
                continue
        rebuilt.extend(items[index + 1:end])
        index = end
    data["items"] = rebuilt
    return data

