"""Chat and project management for the mobile bridge.

Extracted from ``mobile_bridge`` — opening/following chats and listing
projects and their sessions for the phone."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

# ---------------------------------------------------------------------------
# Chats and projects
# ---------------------------------------------------------------------------
# The phone follows the desktop's open chat until it opens or starts one of its
# own; "Follow desktop" goes back. Projects are the code folders: opening a
# project session makes it the current code conversation for both devices,
# because the code folder and conversation are shared settings.
_PROJECTS = None
_CHAT_FIELDS = ("name", "title", "age", "subtitle", "preview", "turns", "updated", "provider")
_SESSION_FIELDS = ("id", "title", "subtitle", "age", "updated", "kind", "directory")


def _project_service():
    global _PROJECTS
    if _PROJECTS is None:
        from freeda_app.surfaces import workspace
        _PROJECTS = workspace._OpenCodeProjectService()
    return _PROJECTS


def _chat_state() -> dict:
    active = Path(_mb().client.active_session_path() or "").name if _mb().client else ""
    return {"following": bool(getattr(_mb().client, "follow_lead", True)), "active": active}


def _live_session(params: dict | None = None) -> str | None:
    """The journal session the phone is showing.

    An explicit ``session`` wins; otherwise resolve the conversation this
    bridge's own turns are journaled under for the current mode, so a turn
    running in another chat is never read as this one's. The desktop resolves
    the same key in ``WorkspaceApi._live_view_session`` (decision 0041).
    """
    try:
        from freeda_app.runtime import live_turn

        explicit = str((params or {}).get("session") or "").strip()
        if explicit:
            if explicit.startswith(("conv:", "chat:")):
                explicit = explicit.split(":", 1)[1]
            return explicit
        return live_turn.session_for(_mb().phone_mode(), _mb().client) or None
    except Exception:  # noqa: BLE001 - a bad lookup must not break the socket
        return None


def list_chats(limit: int = 60) -> dict:
    from freeda_app.runtime import freeda_sessions
    if _mb().client is not None:
        _mb().client.sync_shared_chat()
    state = _chat_state()
    rows = []
    for row in freeda_sessions.list_sessions()[:limit]:
        item = {k: row.get(k) for k in _CHAT_FIELDS}
        item["active"] = row.get("name") == state["active"]
        rows.append(item)
    return {"chats": rows, **state}


def _chat_result() -> dict:
    mode = _mb().phone_mode()
    page = _mb().chat_history_page(mode)
    return {**page, "modes": _mb().modes_info(), **_chat_state()}


def open_chat(name: str) -> dict:
    from freeda_app.runtime import freeda_sessions
    name = str(name or "")
    if not name or Path(name).name != name:
        raise ValueError("invalid chat name")
    path = freeda_sessions.session_path(name)
    if not path.is_file():
        raise ValueError("That chat no longer exists.")
    _mb().client.follow_lead = False
    _mb().client.resume_session(path)
    _mb()._save_phone_state(chat=str(path), follow=False)
    if _mb().phone_mode() == "code":
        _mb().set_phone_mode("chat")
    return _chat_result()


def new_chat() -> dict:
    """A fresh transcript for the phone alone (the desktop's chat is untouched)."""
    from freeda_app.runtime.local_qwen_client import _agent
    folder = Path(_agent().SESSION_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"freeda-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    while path.exists():
        time.sleep(1)
        path = folder / f"freeda-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    path.touch()
    _mb().client.follow_lead = False
    _mb().client.resume_session(path)
    _mb()._save_phone_state(chat=str(path), follow=False)
    return _chat_result()


def follow_desktop() -> dict:
    _mb().client.unpin_resumed()
    _mb().client.follow_lead = True
    _mb()._save_phone_state(chat=None, follow=True)
    _mb().client.sync_shared_chat()
    return _chat_result()


def restore_phone_chat() -> None:
    """After a bridge restart, return to the chat the phone had open."""
    if _mb().client is None:
        return
    state = _mb()._phone_state()
    if state.get("follow", True):
        return
    _mb().client.follow_lead = False
    chat = state.get("chat")
    if chat and Path(chat).is_file():
        try:
            _mb().client.resume_session(Path(chat))
        except Exception as exc:
            _mb().log(f"could not reopen the phone's chat: {exc}")


def list_projects() -> dict:
    from freeda_app.runtime import code_backend
    current = os.path.realpath(code_backend.workdir())
    try:
        rows = _mb()._project_service().list_projects().get("projects") or []
        error = ""
    except Exception as exc:
        rows, error = [], str(exc)
    # One folder can map to more than one OpenCode project (a git project and a
    # directory project share a canonical path). Fold those into a single row
    # keyed by the real path and keep every id, so the drawer never renders two
    # rows with the same key and no session is lost.
    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        real = os.path.realpath(r.get("path") or "")
        if real in seen:
            continue
        seen.add(real)
        ids = [i for i in (r.get("ids") or []) if i]
        pid = r.get("id") or ""
        if pid and pid not in ids:
            ids.insert(0, pid)
        out.append({"id": pid, "ids": ids, "name": r.get("name") or "",
                    "path": r.get("path") or "", "current": real == current})
    # Folders Freeda has run code turns in, even without an OpenCode project.
    for path in [current, *(code_backend.settings().get("conversations") or {})]:
        real = os.path.realpath(path)
        if real not in seen and os.path.isdir(real):
            seen.add(real)
            out.append({"id": "", "ids": [], "name": os.path.basename(real) or real,
                        "path": real, "current": real == current})
    out.sort(key=lambda r: (not r["current"], r["name"].lower()))
    return {"projects": out, "error": error}


def project_sessions(project_id: str, path: str, limit: int = 40, ids: str = "") -> dict:
    from freeda_app.runtime import code_backend
    from freeda_app.surfaces import workspace
    wanted = str(ids or "").strip() or str(project_id or "").strip()
    data = {"sessions": []}
    if wanted:
        try:
            data = _mb()._project_service().list_sessions(wanted)
        except Exception as exc:
            _mb().log(f"project sessions: {exc}")
    workspace.weave_code_conversations(data, path)
    conv = code_backend.conversation()
    entry = code_backend._load_sessions().get(conv) or {}
    oc = str(((entry.get("backends") or {}).get("opencode") or {}).get("session") or "")
    rows = []
    for row in (data.get("sessions") or [])[:limit]:
        item = {k: row.get(k) for k in _SESSION_FIELDS}
        item["active"] = row.get("id") in (oc, workspace.CONV_PREFIX + conv) and bool(row.get("id"))
        rows.append(item)
    return {"sessions": rows}


def open_project_session(session_id: str, path: str) -> dict:
    """Continue a project session in code mode (shared with the desktop)."""
    from freeda_app.runtime import code_backend
    from freeda_app.surfaces import workspace
    session_id = str(session_id or "")
    if session_id.startswith(workspace.CONV_PREFIX):
        code_backend.adopt_conversation(session_id[len(workspace.CONV_PREFIX):], path)
    elif session_id:
        svc = _mb()._project_service()
        page = svc.session_transcript(session_id)
        if isinstance(page, dict) and str(page.get("parentID") or ""):
            # A subagent child session is read-only; opening it would link the
            # child and move the conversation's session pointer (incident 001).
            raise ValueError("that is a subagent session; open its parent session instead")
        conv, _ = code_backend.adopt("opencode", session_id, path)
        code_backend.sync_native(conv, "opencode", svc.native_rows(svc.cached_messages(session_id)))
    elif path:
        code_backend.set_folder(path)
    else:
        raise ValueError("a session or folder is required")
    # Code turns would otherwise go to the pinned chat's conversation.
    _mb().client.unpin_resumed()
    _mb().client.follow_lead = False
    _mb()._save_phone_state(chat=None, follow=False, mode="code")
    return _chat_result()



