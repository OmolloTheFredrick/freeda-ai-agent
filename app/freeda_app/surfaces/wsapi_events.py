"""WorkspaceApi client-event and backend/voice methods.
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


def _on_client_event(self, kind: str, payload: Optional[dict[str, Any]]) -> None:
    p = payload or {}
    # Mode changes must reach the UI even outside a workspace turn, so this
    # is handled before the active-turn guard below.
    if kind == "mode":
        mode = str(p.get("mode") or "")
        if mode:
            self._emit("mode", {"mode": mode})
        return
    with self._lock:
        if not self._active or self._stop:
            return

    if kind == "route":
        self._emit("route", {"label": p.get("label", "")})
    elif kind == "brain_switch":
        brain = str(p.get("brain", ""))
        label = p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}"
        self._emit("brain_switch", {
            "brain": brain, "label": label,
            "provider": p.get("provider", ""), "model": p.get("model", ""),
        })
        self._log(f"brain switch: {brain} -> {label}")
    elif kind == "brain_model":
        # The model this turn is running on, so the Model widget tracks the
        # chain instead of a static default. Code mode reports its own.
        self._emit("brain_model", {
            "brain": str(p.get("brain", "")),
            "label": p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}",
            "provider": p.get("provider", ""), "model": p.get("model", ""),
            "srv": str(p.get("srv", "")),
        })
    elif kind == "reasoning":
        text = str(p.get("text", ""))
        if text:
            self._emit("reasoning", {"text": text})
        # Deltas arrive per token; throttle so the activity log stays readable.
        now = time.monotonic()
        if now - self._last_reason >= 0.6:
            self._last_reason = now
            self._log("thinking: " + str(p.get("text", ""))[:80])
    elif kind == "tool_start":
        name = str(p.get("name", "tool"))
        call = str(p.get("call_id") or "")
        with self._lock:
            self._tool_seq += 1
            tid = f"t{self._tool_seq}"
            entry = (tid, time.monotonic())
            if call:
                self._tool_calls[call] = entry
            else:
                self._tool_ids.setdefault(name, []).append(entry)
        frame: dict[str, Any] = {"id": tid, "name": name,
                                 "args": p.get("args") or {}}
        for key in ("parent_call_id", "agent", "child_session"):
            if p.get(key):
                frame[key] = p[key]
        self._emit("tool_start", frame)
    elif kind == "tool_end":
        name = str(p.get("name", "tool"))
        call = str(p.get("call_id") or "")
        with self._lock:
            stack = self._tool_ids.get(name) or []
            if call and call in self._tool_calls:
                tid, started = self._tool_calls.pop(call)
            else:
                tid, started = (
                    stack.pop(0) if stack else (f"t{self._tool_seq}", time.monotonic())
                )
        ms = int((time.monotonic() - started) * 1000)
        frame = {"id": tid, "name": name,
                 "result": p.get("result") or "",
                 "error": bool(p.get("error")),
                 "ms": ms}
        for key in ("parent_call_id", "agent", "child_session"):
            if p.get(key):
                frame[key] = p[key]
        self._emit("tool_end", frame)
    elif kind == "text":
        text = str(p.get("text", ""))
        if text:
            with self._lock:
                self._streamed += text
            self._emit("text", {"text": text})
    elif kind == "error":
        self._emit("error", {"error": str(p.get("error", "unknown"))})
    elif kind == "notice":
        # Non-fatal status (retries, compaction, approvals, folder lock).
        note = {k: str(p.get(k) or "") for k in ("tone", "icon", "label", "detail")}
        self._emit("notice", note)
        self._log(note["label"] + (f": {note['detail'][:100]}" if note["detail"] else ""))
    elif kind in {"delegation_start", "delegation_end", "delegation_wait"}:
        # Keep this lifecycle in the canonical live-turn journal so every
        # bridge reader sees the same delegated-work progress.
        self._emit(kind, dict(p))
    elif kind == "model":
        self._emit("model", {k: str(p.get(k) or "") for k in ("backend", "id", "name")})
    elif kind == "opencode_session":
        session_id = str(p.get("session_id") or "")
        conv = str(p.get("conversation") or "")
        cwd = str(p.get("cwd") or "")
        if session_id and conv:
            from freeda_app.runtime import code_backend
            code_backend.register_session(conv, "opencode", session_id, cwd)
            self.watch_code_compactions(session_id, conv)


def get_code_backend(self) -> dict[str, Any]:
    """Backend, folder and Copilot status for the composer's backend chip."""
    from freeda_app.runtime import code_backend
    from freeda_app.runtime import codex_agent
    from freeda_app.runtime import copilot_agent

    s = code_backend.settings()
    return {"backend": s["backend"], "folder": code_backend.folder(),
            "workdir": code_backend.workdir(), "copilot_model": s.get("copilot_model") or "",
            "codex_model": s.get("codex_model") or "",
            "copilot": copilot_agent.agent().status(),
            "codex": codex_agent.agent().status(),
            "busy": code_backend.holder(code_backend.workdir())}


def set_code_backend(self, backend: str) -> dict[str, Any]:
    from freeda_app.runtime import code_backend
    from freeda_app.runtime import codex_agent
    from freeda_app.runtime import copilot_agent

    name = code_backend.set_backend(backend)
    if name == "copilot" and copilot_agent.available():
        copilot_agent.agent().start()
    elif name == "codex" and codex_agent.available():
        codex_agent.agent().start()
    self._log(f"code backend -> {_facade()._OpenCodeProjectService._BACKEND_NAMES.get(name, name)}")
    return self.get_code_backend()


def set_code_folder(self, path: str) -> dict[str, Any]:
    from freeda_app.runtime import code_backend

    try:
        folder = code_backend.set_folder(path)
    except ValueError as exc:
        self._log(f"code folder: {exc}")
        return {**self.get_code_backend(), "error": str(exc)}
    if folder:
        self._log(f"code folder -> {folder}")
    return self.get_code_backend()


def set_copilot_model(self, model: str) -> dict[str, Any]:
    from freeda_app.runtime import code_backend

    code_backend.update(copilot_model=str(model or ""))
    self._log(f"copilot model -> {model or 'auto'}")
    return self.get_code_backend()


def set_codex_model(self, model: str) -> dict[str, Any]:
    from freeda_app.runtime import code_backend

    code_backend.update(codex_model=str(model or ""))
    self._log(f"codex model -> {model or 'default'}")
    return self.get_code_backend()


def codex_models(self) -> dict[str, Any]:
    from freeda_app.runtime import codex_agent

    if not codex_agent.available():
        return {"models": [], "error": "Codex CLI not found (npm i -g @openai/codex)"}
    cx = codex_agent.agent()
    models = cx.models(wait=25.0)
    return {"models": models, "error": "" if models else (cx.status().get("error") or "Codex did not list models")}


def copilot_models(self) -> dict[str, Any]:
    from freeda_app.runtime import copilot_agent

    if not copilot_agent.available():
        return {"models": [], "error": "github-copilot-sdk is not installed"}
    cp = copilot_agent.agent()
    models = cp.models(wait=25.0)
    status = cp.status()
    return {"models": models, "login": status.get("login", ""),
            "error": "" if models else (status.get("error") or "Copilot did not list models")}


def _MODE_LABELS(self) -> dict[str, str]:
    """Mode display names, from the shared config (freeda.modes.json)."""
    try:
        from freeda_app.runtime import context as _ctx

        return dict(_ctx.MODE_LABELS)
    except Exception:  # noqa: BLE001 - a broken config must not block a switch
        return {"chat": "Chat Mode", "plan": "Brain Mode",
                "work": "Work Mode", "code": "Code Mode"}


def modes_info(self) -> dict[str, Any]:
    """The selectable modes and models, from the one shared config.

    The set is what this window can switch to (``_TOGGLES``); the labels,
    tiers and model names come from ``context`` (``freeda.modes.json``), so
    the mode dropdown and the phone read one source.
    """
    try:
        from freeda_app.runtime import context as ctx

        ctx.reload_tool_config()
        return {
            "default": ctx.DEFAULT_MODE,
            "modes": [{"id": m, "label": ctx.label_for_mode(m),
                       "tier": ctx.MODE_TIERS.get(m, "")} for m in self._TOGGLES],
            "models": list(ctx.MODELS),
        }
    except Exception as exc:  # noqa: BLE001 - never break the header
        return {"modes": [], "models": [], "error": f"{type(exc).__name__}: {exc}"}


def _set_mode(self, mode: str) -> None:
    mode = str(mode or "").strip().lower()
    if mode in self._TOGGLES:
        self._mode = mode
    b, w, c = self._TOGGLES.get(mode, (0, 1, 0))
    try:
        from freeda_app.runtime import assistant

        assistant.set_modes(b, w, c)
    except Exception as exc:
        print(f"[workspace] set_modes failed: {exc}", flush=True)


def _current_mode(self) -> str:
    """The mode in effect for this window: last applied, else the assistant's."""
    if self._mode:
        return self._mode
    try:
        from freeda_app.runtime import assistant

        m = assistant.get_modes()
    except Exception:
        return "chat"
    return ("code" if m.get("code") else "work" if m.get("work")
            else "plan" if m.get("brain") else "chat")


def _conversation_title(self, conv: str) -> str:
    """The project session's title, for the mode-change card."""
    try:
        from freeda_app.runtime import code_backend

        rows = code_backend.read_turns(conv)
    except Exception:  # noqa: BLE001 - the card still renders without it
        return ""
    stored = str(code_backend.record(conv).get("title") or "").strip()
    if stored:
        return stored
    first = next((str(r.get("content") or "") for r in rows
                  if r.get("role") == "user"), "")
    return " ".join(first.split())[:80]


def _chat_session_resumed(self) -> bool:
    """Whether the next turn continues a resumed PyClaw chat session.

    Mirrors ``_resolve_code_conversation``, which lands a turn in the
    resumed transcript whenever one is pinned. Falls back to the client's
    ``_resumed`` when no accessor is available.
    """
    client = self._client()
    if client is None:
        return False
    fn = getattr(client, "has_resumed_session", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001 - treat an error as not resumed
            return False
    return getattr(client, "_resumed", None) is not None


def _open_session(self) -> tuple[str, str]:
    """Which session a turn would be recorded in now: ``(kind, where)``.

    A resumed chat session wins over the project conversation, mirroring
    ``_resolve_code_conversation`` (the next turn continues the resumed
    transcript wherever the pointer sits). Otherwise the open project
    conversation is the anchor. ``("", "")`` means neither is live, so a
    plain switch is not carded.
    """
    if self._chat_session_resumed():
        return "chat", self._chat_title
    if self._open_conv:
        return "project", self._conversation_title(self._open_conv)
    return "", ""


def _confirm_mode_change(self, mode: str, previous: str, kind: str,
                         where: str) -> bool:
    """Ask the owner before a switch that would touch a live session.

    Returns True only when they approve. With no connected card sink (a
    headless run, or a window mid-load) the switch is allowed to proceed, so
    a missing UI can never wedge the mode change.
    """
    try:
        from freeda_app.runtime import approvals

        if not approvals.has_sink():
            return True
    except Exception:  # noqa: BLE001 - no broker, no confirmation
        return True
    label = self._MODE_LABELS
    if kind == "chat":
        heading = "Changing mode with a chat session resumed"
        meta_label = "Resumed chat"
        if where:
            context = (f'and the chat session "{where}" is still resumed. A turn '
                       "you send after the switch continues that transcript.")
        else:
            context = ("and a chat session is still resumed. A turn you send after "
                       "the switch continues that transcript.")
    else:
        heading = "Changing mode with a project session open"
        meta_label = "Open session"
        if where:
            context = (f'and the project session "{where}" is still open. A turn you '
                       "send after the switch is recorded in that session's conversation.")
        else:
            context = ("and a project session is still open. A turn you send after "
                       "the switch is recorded in that session's conversation.")
    try:
        decision = approvals.request_approval(
            title=heading,
            message=(
                f"This window is switching from {label.get(previous, previous)} to "
                f"{label.get(mode, mode)}, {context}"),
            meta=[{"label": "Mode",
                   "value": f"{label.get(previous, previous)} -> {label.get(mode, mode)}"},
                  {"label": meta_label, "value": where or self._open_conv}],
            question=f"Switch to {label.get(mode, mode)}?",
            approve_label=f"Switch to {label.get(mode, mode)}",
            deny_label=f"Stay in {label.get(previous, previous)}",
            kind="mode_change",
        )
    except Exception as exc:  # noqa: BLE001 - never block a mode change
        print(f"[workspace] mode-change approval failed: {exc}", flush=True)
        return True
    return bool(decision)


def ask(self, text: str, mode: str, files: Optional[list] = None) -> None:
    """Run one Freeda turn in the background; events stream over the bridge."""
    text = (text or "").strip()
    files = [f for f in (files or []) if isinstance(f, dict) and f.get("path")]
    if files:
        from freeda_app.runtime import attachments

        # Code agents open the files themselves; the other modes also get
        # small text files and PDF/Office text inlined (images are sent as
        # image parts by local_qwen_client).
        text = (text or "See the attached files.") + attachments.format_block(
            files, inline_text=(mode != "code"))
        self._log(f"attached {len(files)} file{'s' if len(files) != 1 else ''}")
    if not text:
        return
    self._set_mode(mode)
    with self._lock:
        self._active = True
        self._stop = False
        self._streamed = ""
        self._tool_ids = {}
        self._tool_calls = {}
    threading.Thread(target=self._run, args=(text,), daemon=True).start()


def _run(self, text: str) -> None:
    started = time.monotonic()
    self._begin_chat_journal(text)
    reply, error, usage, context = "", None, {}, None
    result: dict[str, Any] = {}
    response_at = 0.0
    try:
        from freeda_app.runtime import assistant

        prompt_observer = getattr(self, "_prompt_observer", None)
        if callable(prompt_observer):
            result = assistant.ask(text, source="workspace",
                                   prompt_observer=prompt_observer) or {}
        else:
            result = assistant.ask(text, source="workspace") or {}
        response_at = time.time()
        reply = result.get("reply") or ""
        error = result.get("error")
        usage = result.get("usage") or {}
        context = result.get("_context")
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    with self._lock:
        stopped = self._stop
        streamed = self._streamed
        self._active = False
    if stopped:
        self._finish_chat_journal("stopped", note="The turn was stopped.")
        return

    if error:
        self._finish_chat_journal("error", error=str(error))
        self._emit("error", {"error": str(error)})
    elif reply:
        tail = reply[len(streamed):] if reply.startswith(streamed) else ""
        if tail:
            self._emit("text", {"text": tail})

        # TTS keeps assistant.busy set after the text is ready. Wait for it
        # so a quick follow-up doesn't bounce off "Freeda is still working."
        from freeda_app.runtime import assistant

        deadline = time.monotonic() + min(30.0, max(8.0, len(reply) * 0.06))
        while time.monotonic() < deadline:
            with self._lock:
                should_stop = self._stop
            if should_stop:
                self._finish_chat_journal("stopped", note="The turn was stopped.")
                return
            if not getattr(assistant.Z, "b", False):
                break
            time.sleep(0.1)

    client = self._client()
    sid = str(getattr(client, "last_usage_session", "") or "") if client else ""
    source = str(getattr(client, "last_usage_source", "") or "freeda") if client else "freeda"
    measured = _facade()._usage_context(source, sid)
    if measured:
        if isinstance(context, dict):
            measured = {**context, "session": measured.get("session")}
        context = measured
    if sid:
        self._js("window.FreedaBridge && FreedaBridge.setUsageSession && "
                 f"FreedaBridge.setUsageSession({json.dumps({'source': source, 'id': sid})})")
    if context:
        self._js("window.FreedaBridge && FreedaBridge.setContext("
                 f"{json.dumps(context)})")
    else:
        total = usage.get("total_tokens") if isinstance(usage, dict) else None
        if total:
            self._js(f"window.FreedaBridge && FreedaBridge.setContext({int(total)})")

    # Throughput: prefer the real number the client measured; fall back to
    # a rough reply-length estimate only when the client had none.
    tps = None
    if isinstance(context, dict):
        tps = context.get("tps")
    if not tps:
        elapsed = time.monotonic() - started
        if reply and elapsed >= 0.25:
            tps = round((len(reply) / 4) / elapsed, 1)
    if tps:
        self._js(f"window.FreedaBridge && FreedaBridge.setTps({float(tps):.1f})")
    else:
        self._js("window.FreedaBridge && FreedaBridge.setTps(null)")
    if reply:
        self._emit("turn_metrics", {
            "model": str(result.get("model") or ""),
            "tps": float(tps or 0.0),
            "response_at": response_at or time.time(),
        })
    self._finish_chat_journal("error" if error else "complete", reply=reply,
                              error=str(error or ""))
    self._js("window.FreedaBridge && FreedaBridge.usageChanged && FreedaBridge.usageChanged()")
    self._emit("done", {})


def set_mode(self, mode: str) -> dict[str, Any]:
    """JS -> Python: switch this window's mode, confirming with the owner.

    A plain switch applies at once. When a session a turn would land in is
    live -- a resumed chat transcript, or the project conversation code mode
    is pointed at -- the switch is confirmed through the approvals card
    first, so the owner catches a move that would otherwise record a turn in
    that session from another mode. Returns ``{"ok": bool, "mode": <mode now
    in effect>}``; a denied or timed-out card leaves the previous mode.
    """
    mode = str(mode or "").strip().lower()
    previous = self._current_mode()
    if mode not in self._TOGGLES:
        return {"ok": False, "mode": previous}
    if mode == previous:
        return {"ok": True, "mode": mode}
    kind, where = self._open_session()
    if kind and not self._confirm_mode_change(mode, previous, kind, where):
        self._set_mode(previous)
        self._emit("mode", {"mode": previous})
        self._log(f"mode change to {mode} cancelled")
        return {"ok": False, "mode": previous}
    self._set_mode(mode)
    self._log(f"mode -> {mode}")
    return {"ok": True, "mode": mode}


def new_session(self) -> None:
    self._open_conv = ""
    self._chat_title = ""
    rotated = []
    try:
        from freeda_app.runtime import assistant

        client = getattr(assistant.Z, "c", None)
        if client is not None:
            rotated = client.reset_session()
    except Exception as exc:
        print(f"[workspace] new session failed: {exc}", flush=True)
    self._js("window.FreedaBridge && FreedaBridge.newSession && "
             "FreedaBridge.newSession()")
    self._log("new session" + (f" · {len(rotated)} archived" if rotated else ""))


def stop(self) -> None:
    with self._lock:
        self._stop = True
    aborted = False
    try:
        from freeda_app.runtime import assistant

        aborted = bool(assistant.stop())
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[workspace] stop failed: {exc}", flush=True)
    if not aborted:
        # The turn is owned by another process (the phone bridge). Drop a
        # stop marker the owner notices at its next stream event.
        try:
            from freeda_app.runtime import live_turn

            snap = live_turn.snapshot()
            turn_id = str(snap.get("id") or "")
            if turn_id and str(snap.get("status")) == "active":
                aborted = live_turn.request_stop(turn_id)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] cross-surface stop failed: {exc}", flush=True)
    self._log("stop requested" + (" · turn aborted" if aborted else ""))


def toggle_voice(self, on: bool) -> None:
    os.environ["FREEDA_TTS"] = "1" if on else "0"
    self._log(f"voice {'on' if on else 'off'}")

