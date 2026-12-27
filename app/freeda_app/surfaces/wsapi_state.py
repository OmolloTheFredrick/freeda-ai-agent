"""WorkspaceApi presenter state, sync and tool methods.
Extracted methods of ``WorkspaceApi``."""
from __future__ import annotations

import base64
import difflib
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


def _reminder_action(cls, action: str, rid: str, extra: dict[str, Any]) -> dict[str, Any]:
    import time as _time

    try:
        from freeda_core import access, reminders as store
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "due": 0}
    owner = access.OWNER_LOCAL
    try:
        if action == "add":
            due = cls._resolve_due_text(extra.get("due"), _time.time())
            store.add(owner, str(extra.get("text") or ""), due)
            ok = True
        elif action == "done":
            ok = store.set_done(owner, str(rid or ""), True)
        elif action == "undo":
            ok = store.set_done(owner, str(rid or ""), False)
        elif action == "snooze":
            raw = extra.get("minutes")
            minutes = int(float(raw)) if raw not in (None, "") else store.DEFAULT_SNOOZE_MINUTES
            store.snooze(owner, str(rid or ""), minutes)
            ok = True
        else:
            ok = store.delete(owner, str(rid or ""))
    except PermissionError as exc:
        return {"ok": False, "error": str(exc), "due": store.due_count()}
    except (ValueError, KeyError) as exc:
        return {"ok": False, "error": str(exc), "due": store.due_count()}
    return {"ok": bool(ok), "due": store.due_count()}


def detach(self) -> None:
    self._close_ide()
    try:
        from freeda_app.runtime import approvals

        approvals.clear_sink(self._approval_sink)
        approvals.off_close(self._approval_closer)
        # A card nobody can answer must not leave a tool waiting: deny it.
        approvals.deny_all("the Freeda workspace was closed")
    except Exception:
        pass
    if not self._registered:
        return
    try:
        from freeda_app.runtime import assistant

        assistant.remove_sink(self._sink)
    except Exception:
        pass
    self._registered = False


def set_presenter(self, fn: Optional[Any]) -> None:
    """Register a callback that raises the window before a card is shown."""
    self._presenter = fn


def sync_state(self) -> None:
    """Push the current Freeda mode into a freshly loaded page."""
    # Sessions do not depend on assistant being configured, so populate the
    # sidebar before anything that can bail out.
    self._js("window.FreedaBridge && FreedaBridge.refreshSessions && "
             "FreedaBridge.refreshSessions()")
    self._js("window.FreedaBridge && FreedaBridge.refreshProjects && "
             "FreedaBridge.refreshProjects()")
    try:
        from freeda_app.runtime import assistant

        m = assistant.get_modes()
    except Exception:
        return
    mode = ("code" if m.get("code") else
            "work" if m.get("work") else
            "plan" if m.get("brain") else "chat")
    self._js(f"window.FreedaBridge && FreedaBridge.setMode({json.dumps(mode)})")
    voice = os.environ.get("FREEDA_TTS", "1") != "0"
    self._js(f"window.FreedaBridge && FreedaBridge.setVoice({json.dumps(voice)})")


def get_tools(self, mode: str) -> dict[str, Any]:
    """Tools the agent would get for a mode, merged with config metadata."""
    from freeda_app.runtime import context as ctx

    mode = str(mode or "").strip().lower()
    if mode != "terminal" and mode not in self._TOGGLES:
        mode = "work"
    if mode == "terminal":
        # The terminal is its own device mode, outside the orb toggles.
        modes = {"terminal"}
    else:
        b, w, c = self._TOGGLES[mode]
        modes = ctx.active_modes_from_toggles(b, w, c)
    note = ctx.ui_note(mode)
    if mode == "code":
        note = self._code_tools_note() or note
    try:
        from freeda_app.runtime import assistant

        client = getattr(assistant.Z, "c", None)
        if client is None:
            raise RuntimeError("model client not ready")
        discovered = client.describe_tools(modes)
    except Exception as exc:
        print(f"[workspace] tools for {mode} failed: {exc}", flush=True)
        return {"mode": mode, "tools": [], "missing": [],
                "note": note or f"Tools unavailable: {exc}"}

    snapshot = ctx.tools_snapshot(modes, discovered)
    return {"mode": mode, "note": note, **snapshot}


def _code_tools_note(self) -> str:
    """Tools-panel text for code mode, naming the selected backend."""
    try:
        from freeda_app.runtime import code_backend

        text = self._CODE_TOOL_NOTES.get(code_backend.backend(), "")
    except Exception:
        return ""
    return (text + " Freeda's own tools aren't used; edits and commands ask "
            "for approval here.") if text else ""


def model_info(self, mode: str = "") -> dict[str, Any]:
    """The model the next turn will use in a mode, for the Model widget.

    Reads the same chain ordering the turn loop walks, so the panel shows
    what will actually run rather than a fixed default. Code mode reports
    the OpenCode model instead; Copilot and Codex models come from the
    backend chip, which the page already tracks.
    """
    from freeda_app.runtime import brains
    from freeda_app.runtime import context as ctx

    mode = str(mode or "").strip().lower()
    if mode == "terminal":
        brain = "terminal"
        info: dict[str, Any] = {"mode": "terminal", "brain": brain}
    else:
        if mode not in self._TOGGLES:
            mode = "work"
        b, w, c = self._TOGGLES[mode]
        brain = ctx.brain_for_modes(ctx.active_modes_from_toggles(b, w, c))
        info = {"mode": mode, "brain": brain}
    if brain == "code":
        # The exact `--model` the next OpenCode turn passes (env override,
        # forced model, or the code brain's next candidate).
        info["opencode"] = ""
        client = self._client()
        if client is not None and hasattr(client, "_opencode_provider"):
            try:
                info["opencode"] = str(client._opencode_provider().model or "")
            except Exception as exc:
                print(f"[workspace] opencode next model: {exc}", flush=True)
        if not info["opencode"]:
            try:
                from freeda_app.runtime import opencode_model

                info["opencode"] = opencode_model.get_opencode_model() or ""
            except Exception as exc:
                print(f"[workspace] opencode model: {exc}", flush=True)
        return info
    try:
        cand = brains.upcoming(brain)
    except Exception as exc:
        print(f"[workspace] model info for {mode}: {exc}", flush=True)
        return {**info, "error": f"{type(exc).__name__}: {exc}"}
    if cand is None:
        return info
    info.update({
        "provider": cand.provider,
        "model": cand.model,
        "label": cand.label,
        "srv": cand.endpoint,
    })
    return info


def terminal_info(self) -> dict[str, Any]:
    """Terminal mode's model chain and toolset, for its diagnostics widget.

    The terminal keeps its own mode on the Mac, so this reads the
    ``terminal`` brain and the terminal mode's tool list without moving the
    workspace's mode.
    """
    from freeda_app.runtime import brains
    from freeda_app.runtime import context as ctx

    data: dict[str, Any] = {
        "mode": "terminal",
        "brain": "terminal",
        "label": ctx.label_for_mode("terminal"),
        "tools": 0,
        "chain": [],
        "note": ctx.ui_note("terminal"),
    }
    try:
        snapshot = self.get_tools("terminal")
        data["tools"] = len(snapshot.get("tools") or [])
        data["missing"] = len(snapshot.get("missing") or [])
        data["note"] = snapshot.get("note") or data["note"]
    except Exception as exc:  # noqa: BLE001 - a widget never fails
        print(f"[workspace] terminal tools: {exc}", flush=True)
    try:
        health = brains.health("terminal")
        # One row per model: a provider key pool expands into several
        # candidates, and the widget should not repeat the same model.
        rows: dict[tuple[str, str], dict[str, Any]] = {}
        for cand in brains.chain("terminal"):
            state = health.get(cand.id) or {}
            row = rows.setdefault((cand.provider, cand.model), {
                "provider": cand.provider,
                "model": cand.model,
                "label": f"{cand.provider}/{cand.model}",
                "available": False,
                "cooldown_s": 0,
            })
            if state.get("available", True):
                row["available"] = True
                row["cooldown_s"] = 0
            elif not row["available"]:
                row["cooldown_s"] = max(
                    row["cooldown_s"], round(float(state.get("cooldown_s") or 0)))
        data["chain"] = list(rows.values())
    except Exception as exc:  # noqa: BLE001
        data["error"] = f"{type(exc).__name__}: {exc}"
    try:
        cand = brains.upcoming("terminal")
        if cand is not None:
            data.update({"provider": cand.provider, "model": cand.model,
                         "model_label": f"{cand.provider}/{cand.model}",
                         "srv": cand.endpoint})
    except Exception as exc:  # noqa: BLE001
        print(f"[workspace] terminal model: {exc}", flush=True)
    return data


def set_terminal_brain(self, provider: str, model: str = "") -> dict[str, Any]:
    """Make a chain candidate the terminal brain's head."""
    try:
        from freeda_app.runtime import brains

        brains.set_head("terminal", str(provider or "").strip(),
                        model=(str(model or "").strip() or None))
        return {"ok": True, **self.terminal_info()}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def reset_terminal_brain(self) -> dict[str, Any]:
    """Clear the terminal brain's failure cooldowns."""
    try:
        from freeda_app.runtime import brains

        brains.reset_cooldowns("terminal")
        return {"ok": True, **self.terminal_info()}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def list_projects(self) -> dict[str, Any]:
    """Return known OpenCode projects for the workspace sidebar."""
    try:
        return self._opencode_projects.list_projects()
    except Exception as exc:
        message = f"Could not load OpenCode projects: {type(exc).__name__}: {exc}"
        print(f"[workspace] {message}", flush=True)
        return {"ok": False, "error": message, "projects": []}


def list_project_sessions(self, project_id: str, folder: str = "") -> dict[str, Any]:
    """Return one project's sessions: OpenCode's own, plus Freeda
    conversations that so far ran only on Copilot in that folder."""
    try:
        data = self._opencode_projects.list_sessions(str(project_id or ""))
    except Exception as exc:
        message = f"Could not load OpenCode sessions: {type(exc).__name__}: {exc}"
        print(f"[workspace] {message}", flush=True)
        return {"ok": False, "error": message, "sessions": []}
    try:
        self._weave_session_list(data, str(folder or ""))
    except Exception as exc:
        print(f"[workspace] code conversations: {exc}", flush=True)
    return data


def _weave_session_list(self, data: dict[str, Any], folder: str) -> None:
    _facade().weave_code_conversations(data, folder)


def delete_project_session(self, session_id: str) -> dict[str, Any]:
    """Delete one OpenCode session from the workspace project browser."""
    with self._lock:
        if self._active:
            return {"ok": False, "error": "Freeda is still working; try again when the turn finishes."}
    session_id = str(session_id or "")
    if session_id.startswith(self._CONV_PREFIX):
        from freeda_app.runtime import code_backend

        if code_backend.delete_conversation(session_id[len(self._CONV_PREFIX):]):
            return {"ok": True}
        return {"ok": False, "error": "That conversation no longer exists."}
    try:
        self._opencode_projects.delete_session(str(session_id or ""))
        return {"ok": True}
    except Exception as exc:
        message = f"Could not delete OpenCode session: {type(exc).__name__}: {exc}"
        print(f"[workspace] {message}", flush=True)
        return {"ok": False, "error": message}


def set_backend_session(self, conversation: str, backend: str,
                        session_id: str) -> dict[str, Any]:
    """JS -> Python: pin a conversation to a chosen backend session.

    The supported way to return a project session to a native session it is
    already linked to (``adopt`` only re-points sessions it has never seen),
    and the way to keep the pointer there. Returns the session now in use.
    """
    from freeda_app.runtime import code_backend

    conv = str(conversation or "")
    if conv.startswith(self._CONV_PREFIX):
        conv = conv[len(self._CONV_PREFIX):]
    backend = str(backend or "").strip().lower()
    session_id = str(session_id or "").strip()
    if not conv or not session_id or backend not in code_backend.BACKENDS:
        return {"ok": False,
                "error": "a conversation, a known backend and a session are required"}
    pinned = code_backend.set_backend_session(conv, backend, session_id)
    if not pinned:
        return {"ok": False, "error": "could not set the session"}
    self._log(f"{backend} session -> {session_id}")
    return {"ok": True, "conversation": conv, "backend": backend,
            "session": pinned}


def usage_summary(self, opts: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Filtered token/context usage for the Usage panel."""
    opts = opts if isinstance(opts, dict) else {}
    try:
        from freeda_app.runtime import usage_metrics

        current = opts.get("current") if isinstance(opts.get("current"), dict) else None
        data = usage_metrics.summary(
            scope=str(opts.get("scope") or "all"),
            current=current,
            source=str(opts.get("source") or "all"),
            model=str(opts.get("model") or ""),
            days=float(opts.get("days") or 0),
            session=str(opts.get("session") or ""),
            session_source=str(opts.get("session_source") or ""),
        )
        return {"ok": True, **data}
    except Exception as exc:
        print(f"[workspace] usage summary: {exc}", flush=True)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def open_project_session(self, session_id: str, folder: str = "") -> dict[str, Any]:
    """Show a project session and continue it on the next code turn.

    The session's Freeda conversation becomes current, so whichever code
    backend is selected picks up this exact session (Copilot is handed the
    OpenCode history and vice versa). Copilot turns are woven in.
    """
    session_id = str(session_id or "")
    with self._lock:
        if self._active:
            return {"ok": False, "error": "Freeda is still working."}
    if session_id.startswith(self._CONV_PREFIX):
        return self._open_conversation(session_id[len(self._CONV_PREFIX):], folder)
    try:
        data = self._opencode_projects.session_transcript(session_id)
        if isinstance(data, dict) and data.get("ok"):
            data["context"] = _facade()._usage_context("opencode", session_id)
    except Exception as exc:
        message = f"Could not load OpenCode session: {type(exc).__name__}: {exc}"
        print(f"[workspace] {message}", flush=True)
        return {"ok": False, "error": message, "items": []}
    if isinstance(data, dict) and str(data.get("parentID") or ""):
        # A subagent child session is read-only; opening it would link the
        # child and move the conversation's session pointer (incident 001).
        return {"ok": False, "conversation": "", "items": [],
                "error": "That is a subagent session; open its parent session instead."}
    try:
        from freeda_app.runtime import code_backend

        conv, _created = code_backend.adopt("opencode", session_id, folder)
        # Turns typed in OpenCode itself join the shared log, so Copilot
        # sees them after a switch.
        synced = code_backend.sync_native(
            conv, "opencode",
            self._opencode_projects.native_rows(self._opencode_projects.cached_messages(session_id)))
        self._continue_code(conv)
        data["conversation"] = conv
        if synced:
            self._log(f"shared log: +{synced} OpenCode messages")
    except Exception as exc:
        print(f"[workspace] could not bind session {session_id}: {exc}", flush=True)
    return data


def _continue_code(self, conv: str) -> None:
    """Make the next code turn go to ``conv`` rather than a resumed chat."""
    self._open_conv = str(conv or "")
    self._chat_title = ""
    client = self._client()
    if client is not None and hasattr(client, "unpin_resumed"):
        client.unpin_resumed()


def _history_text_key(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _opencode_history_rows(self, session_ids: list[str]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for session_id in session_ids:
        try:
            entry = self._opencode_projects._transcript_entry(session_id, refresh=True)
        except Exception as exc:
            print(f"[workspace] OpenCode history {session_id}: {type(exc).__name__}: {exc}",
                  flush=True)
            continue
        messages.extend(m for m in entry.get("messages") or []
                        if isinstance(m, dict) and m.get("type") != "woven")
    messages.sort(key=self._opencode_projects._created)
    rows: list[dict[str, Any]] = []
    text_parts: list[str] = []
    blocks: list[dict[str, Any]] = []

    def append_block(kind: str, text: str) -> None:
        if text and blocks and blocks[-1].get("type") == kind:
            blocks[-1]["text"] += text
        elif text:
            blocks.append({"type": kind, "text": text})

    def flush() -> None:
        text = "\n\n".join(part.strip() for part in text_parts if part.strip()).strip()
        if text or blocks:
            rows.append({"text": text, "blocks": list(blocks), "model": ""})
        text_parts.clear()
        blocks.clear()

    for msg in messages:
        kind = str(msg.get("type") or "").lower()
        if kind == "user":
            flush()
        elif kind == "assistant":
            for part in msg.get("content") or []:
                if not isinstance(part, dict):
                    continue
                part_type = str(part.get("type") or "").lower()
                if part_type == "text":
                    text = str(part.get("text") or "")
                    if text.strip():
                        text_parts.append(text)
                        append_block("text", text)
                elif part_type == "reasoning":
                    append_block("reasoning", str(part.get("text") or ""))
                elif part_type == "tool":
                    item = self._opencode_projects._tool_item(part)
                    blocks.append({"type": "tool", "id": item.get("id", ""),
                                   "name": item.get("name", "tool"),
                                   "args": item.get("args") or {},
                                   "result": item.get("result") or "",
                                   "error": bool(item.get("error")),
                                   "status": item.get("status") or "unknown"})
                elif part_type:
                    blocks.append({"type": "event", "label": part_type,
                                   "payload": part,
                                   "icon": "activity", "tone": "info"})
            if msg.get("error"):
                blocks.append({"type": "event", "label": "OpenCode error",
                               "detail": str(msg.get("error")), "icon": "alert", "tone": "error"})
        elif kind == "compaction":
            blocks.append({"type": "compaction",
                           "summary": str(msg.get("summary") or msg.get("text") or ""),
                           "meta": str(msg.get("reason") or "")})
        elif kind in {"synthetic", "model-switched", "agent-switched", "idle"}:
            items = self._opencode_projects._transcript_items([msg])
            for item in items:
                if item.get("kind") in {"notice", "error", "compaction", "status"}:
                    label = str(item.get("label") or item.get("title") or "Event")
                    if label.startswith(("Model ·", "Model →")):
                        continue
                    block = {"type": item["kind"] if item["kind"] == "compaction" else "event",
                             "label": label,
                             "detail": item.get("detail") or item.get("message") or "",
                             "icon": item.get("icon") or "activity",
                             "tone": item.get("tone") or "info"}
                    blocks.append(block)
    flush()
    return rows


def _native_history_rows(self, conv: str, backend: str) -> list[dict[str, Any]]:
    from freeda_app.runtime import code_backend

    key = (conv, backend)
    if key in self._native_history_cache:
        return self._native_history_cache[key]
    session_ids = code_backend.session_ids_for(conv, backend)
    history: list[dict[str, Any]] = []
    try:
        if backend == "opencode":
            history = self._opencode_history_rows(session_ids)
        elif backend == "copilot" and session_ids:
            from freeda_app.runtime import copilot_agent
            if copilot_agent.available():
                agent = copilot_agent.agent()
                for session_id in session_ids:
                    try:
                        history.extend(agent.history_rows(session_id))
                    except Exception as exc:
                        print(f"[workspace] Copilot history {session_id}: "
                              f"{type(exc).__name__}: {exc}", flush=True)
        elif backend == "codex" and session_ids:
            from freeda_app.runtime import codex_agent
            if codex_agent.available():
                agent = codex_agent.agent()
                for session_id in session_ids:
                    try:
                        history.extend(agent.history_rows(session_id))
                    except Exception as exc:
                        print(f"[workspace] Codex history {session_id}: "
                              f"{type(exc).__name__}: {exc}", flush=True)
    except Exception as exc:
        print(f"[workspace] native history {backend}/{conv}: {type(exc).__name__}: {exc}",
              flush=True)
    self._native_history_cache[key] = history
    return history


def _hydrate_conversation_page(self, conv: str, rows: list[dict[str, Any]]) -> None:
    by_backend: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        blocks = row.get("blocks") if isinstance(row.get("blocks"), list) else []
        has_detail = bool(row.get("reasoning")) or any(
            isinstance(block, dict)
            and str(block.get("type") or "") in {"reasoning", "tool", "event", "compaction"}
            for block in blocks)
        if row.get("role") == "assistant" and not has_detail:
            by_backend.setdefault(str(row.get("backend") or ""), []).append(row)
    for backend, assistant_rows in by_backend.items():
        native_rows = self._native_history_rows(conv, backend)
        unused = set(range(len(native_rows)))
        for index, row in enumerate(assistant_rows):
            source = self._history_text_key(row.get("content"))
            if not source or not unused:
                continue
            scores = [(difflib.SequenceMatcher(None, source,
                       self._history_text_key(native_rows[i].get("text"))).ratio(), i)
                      for i in unused]
            score, match = max(scores, default=(0.0, -1))
            if score < 0.78:
                # Native and canonical streams can differ in whitespace or
                # combine adjacent assistant messages; preserve ordering as
                # a fallback when both streams contain the same turn count.
                ordered = sorted(unused)
                if len(ordered) == len(assistant_rows) - index:
                    match = ordered[0]
                else:
                    continue
            unused.discard(match)
            detailed = native_rows[match].get("blocks") or []
            existing = row.get("blocks") or []
            if detailed:
                row["blocks"] = self._merge_native_blocks(existing, detailed)
                if not row.get("reasoning"):
                    row["reasoning"] = "\n\n".join(
                        str(block.get("text") or "") for block in detailed
                        if block.get("type") == "reasoning")


def _block_key(block: dict[str, Any]) -> tuple[Any, ...]:
    """Identity of a transcript block, used to dedupe native against canonical."""
    kind = str(block.get("type") or "")
    if kind in {"text", "reasoning"}:
        return kind, str(block.get("text") or "")
    if kind == "tool":
        return kind, str(block.get("id") or ""), str(block.get("name") or ""), \
            json.dumps(block.get("args") or {}, sort_keys=True, default=str)
    if kind == "compaction":
        return kind, str(block.get("summary") or "")
    return kind, str(block.get("label") or ""), str(block.get("detail") or "")

