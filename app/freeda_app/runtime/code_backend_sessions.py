"""Native-session linking, turn journal and handoff for the code backends.

Extracted from ``code_backend`` — one _cb().conversation shared by both backends:
the per-backend session ids, the oversized handoff tracking, the markdown
turn journal and the handoff notice. Facade names are reached lazily through
``_cb()`` so this leaf is importable on its own.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from freeda_core import inject, session_model


def _cb():
    """The facade module, lazily — the leaf is imported by the facade's PEP
    562 re-export, so a top-level import here would be circular."""
    import sys
    return sys.modules.get("freeda_app.runtime.code_backend") or __import__("freeda_app.runtime.code_backend", fromlist=["x"])

# ---------------------------------------------------------------------------
# One _cb().conversation shared by both code backends
# ---------------------------------------------------------------------------
# OpenCode and Copilot keep separate native sessions, but they write to the
# same Freeda _cb().conversation: a registry maps the _cb().conversation id to each
# backend's session, and a canonical log records every turn. On a backend
# switch the new backend is handed the turns it has not seen yet.
_sessions_lock = _cb()._SharedLock(_cb().LOCK_DIR / "code_sessions.lock")

_cb()._sessions_sig: Optional[tuple[int, int]] = None


def _conversation_id(conv: Any = None) -> str:
    return str(conv or _cb().conversation())


def _real(path: str) -> str:
    return os.path.realpath(path) if path else ""


def _migrate_legacy(data: dict[str, Any]) -> None:
    """Fold the old Copilot-only map into the shared registry (idempotent)."""
    try:
        legacy = json.loads(_cb().LEGACY_COPILOT_SESSIONS.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(legacy, dict):
        return
    for key, slot in legacy.items():
        if not isinstance(slot, dict):
            continue
        conv, _, cwd = str(key).partition("|")
        sid = str(slot.get("session_id") or "")
        if not conv or not sid:
            continue
        entry = data.setdefault(conv, {})
        backends = entry.setdefault("backends", {})
        current = backends.get("copilot") or {}
        if not current.get("session"):
            current["session"] = sid
            current["cwd"] = _real(cwd)
            current["updated"] = slot.get("updated") or time.time()
            backends["copilot"] = current
        if not entry.get("folder"):
            entry["folder"] = current.get("cwd") or ""


def _backfill_model(data: dict[str, Any]) -> bool:
    """Add the Phase 3 session fields to every registry entry (idempotent).

    Project conversations get ``kind = project``; the physical canonical log is
    the entry's one segment. Never touches a _cb().conversation log.
    """
    changed = False
    for conv, entry in data.items():
        if not isinstance(entry, dict):
            continue
        folder = str(entry.get("folder") or "")
        kind = (session_model.KIND_PROJECT
                if str(conv).startswith("c-") else None)
        if session_model.ensure_entry(
                conv, entry, name=session_model.segment_name(conv),
                kind=kind, project=folder or None):
            changed = True
    return changed


def _principal_id() -> str:
    """The principal this process serves; owner on trusted local paths."""
    try:
        from freeda_core import access

        return str(access.effective().id)
    except Exception:  # noqa: BLE001 - listing must still render
        return session_model.OWNER


def _load_sessions() -> dict[str, Any]:
    with _cb()._sessions_lock:
        sig = _cb()._file_sig(_cb().SESSIONS)
        if _cb()._sessions_cache is not None and sig != _cb()._sessions_sig:
            _cb()._sessions_cache = None
        if _cb()._sessions_cache is None:
            _cb()._sessions_sig = sig
            data: dict[str, Any] = {}
            try:
                loaded = json.loads(_cb().SESSIONS.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                pass
            _migrate_legacy(data)
            if _backfill_model(data):
                _save_sessions(data)
            _cb()._sessions_cache = data
        return _cb()._sessions_cache


def _save_sessions(data: dict[str, Any]) -> None:
    try:
        _cb().SESSIONS.parent.mkdir(parents=True, exist_ok=True)
        tmp = _cb().SESSIONS.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_cb().SESSIONS)
        _cb()._sessions_sig = _cb()._file_sig(_cb().SESSIONS)
    except OSError as exc:
        print(f"[code] could not save session registry: {exc}", flush=True)


def _entry(conv: Any = None) -> dict[str, Any]:
    data = _load_sessions()
    entry = data.setdefault(_conversation_id(conv), {})
    entry.setdefault("folder", "")
    entry.setdefault("last_backend", "")
    entry.setdefault("turns", 0)
    entry.setdefault("backends", {})
    return entry


def _native_session_ids(slot: Any) -> list[str]:
    """All native sessions ever associated with one backend _cb().conversation."""
    if not isinstance(slot, dict):
        return []
    saved = slot.get("session_ids")
    ids = [str(value) for value in saved if value] if isinstance(saved, (list, tuple)) else []
    current = str(slot.get("session") or "")
    if current and current not in ids:
        ids.append(current)
    return ids


def session_for(conv: Any, backend: str, cwd: str = "") -> str:
    """The native session id ``backend`` last used for ``conv`` (or "")."""
    entry = _load_sessions().get(_conversation_id(conv)) or {}
    slot = (entry.get("backends") or {}).get(backend) or {}
    if cwd and slot.get("cwd") and _real(cwd) != slot["cwd"]:
        return ""            # the project folder changed: this id no longer applies
    return str(slot.get("session") or "")


def session_ids_for(conv: Any, backend: str, cwd: str = "") -> list[str]:
    """All native sessions ``backend`` has linked to this _cb().conversation."""
    entry = _load_sessions().get(_conversation_id(conv)) or {}
    slot = (entry.get("backends") or {}).get(backend) or {}
    if cwd and slot.get("cwd") and _real(cwd) != slot["cwd"]:
        return []
    return _native_session_ids(slot)


def native_turns(conv: Any, backend: str) -> int:
    """Turns ``backend`` has run in its current native session for ``conv``.

    Sessions linked before this was tracked are estimated from the log.
    """
    entry = _load_sessions().get(_conversation_id(conv)) or {}
    slot = (entry.get("backends") or {}).get(backend) or {}
    if not slot.get("session"):
        return 0
    if slot.get("native_turns") is not None:
        return int(slot["native_turns"] or 0)
    return sum(1 for r in _cb().read_turns(conv)
               if r.get("backend") == backend and r.get("role") == "user")


def link_session(conv: Any, backend: str, session_id: str, cwd: str = "") -> None:
    """Remember ``backend``'s native session id for ``conv``.

    The **first** id a _cb().conversation's backend gets is pinned, so a later turn
    that reports a *different* id (an in-flight turn, a stray subagent child, or
    a session ``adopt`` joined) cannot move the pointer off the session this
    _cb().conversation is on. Only a deliberate switch --
    :func:`set_backend_session` (the reader opening another session), or the
    OpenCode adapter's rotation / stale-session retry -- moves a pin.
    """
    if not session_id:
        return
    with _cb()._sessions_lock:
        entry = _entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        pinned = str(slot.get("pinned_session") or "")
        if pinned and pinned != str(session_id):
            return
        if not pinned and not str(slot.get("session") or ""):
            # First link: pin it (see the docstring).
            slot["pinned_session"] = str(session_id)
        # Turns run in this native session, so long ones can be rotated.
        same = str(slot.get("session") or "") == str(session_id)
        slot["native_turns"] = (int(slot.get("native_turns") or 0) + 1) if same else 1
        session_ids = _native_session_ids(slot)
        if str(session_id) not in session_ids:
            session_ids.append(str(session_id))
        slot["session_ids"] = session_ids
        slot["session"] = str(session_id)
        slot["updated"] = time.time()
        if cwd:
            slot["cwd"] = _real(cwd)
            entry["folder"] = entry.get("folder") or slot["cwd"]
        _save_sessions(_load_sessions())


def register_session(conv: Any, backend: str, session_id: str, cwd: str = "") -> None:
    """Register a native session while its turn is running, without counting it.

    Like :func:`link_session`, the first id is pinned and a *different* id (an
    in-flight or stray turn) is ignored, so the pointer cannot drift off the
    session the _cb().conversation is on.
    """
    if not session_id:
        return
    with _cb()._sessions_lock:
        entry = _entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        pinned = str(slot.get("pinned_session") or "")
        if pinned and pinned != str(session_id):
            return
        if not pinned and not str(slot.get("session") or ""):
            # First link: pin it (see the docstring).
            slot["pinned_session"] = str(session_id)
        if str(slot.get("session") or "") != str(session_id):
            slot["native_turns"] = 0
        session_ids = _native_session_ids(slot)
        if str(session_id) not in session_ids:
            session_ids.append(str(session_id))
        slot["session_ids"] = session_ids
        slot["session"] = str(session_id)
        slot["updated"] = time.time()
        if cwd:
            slot["cwd"] = _real(cwd)
            entry["folder"] = entry.get("folder") or slot["cwd"]
        _save_sessions(_load_sessions())


def set_backend_session(conv: Any, backend: str, session_id: str,
                        cwd: str = "") -> str:
    """Point ``conv``'s ``backend`` at ``session_id`` and keep it there.

    The reader's explicit choice, unlike :func:`link_session` (which records
    whatever session a turn happened to use): the id is linked *and* pinned, so
    a later turn that reports a different id -- an in-flight turn, or a stray
    session :func:`adopt` joined -- can no longer move the pointer away. This is
    the supported way to return a _cb().conversation to an already-linked session.
    Returns the session now in use ("" when ``session_id`` is empty).
    """
    session_id = str(session_id or "")
    if not session_id:
        return ""
    with _cb()._sessions_lock:
        entry = _entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        previous = str(slot.get("session") or "")
        ids = _native_session_ids(slot)
        if session_id not in ids:
            ids.append(session_id)
        slot["session_ids"] = ids
        slot["session"] = session_id
        slot["pinned_session"] = session_id
        if previous != session_id:
            slot["native_turns"] = 0
        slot.setdefault("native_turns", 0)
        slot["updated"] = time.time()
        if cwd:
            slot["cwd"] = _real(cwd)
            entry["folder"] = entry.get("folder") or slot["cwd"]
        _save_sessions(_load_sessions())
    return session_id


def unpin_backend_session(conv: Any, backend: str) -> bool:
    """Let :func:`link_session` move ``conv``'s ``backend`` pointer again.

    Returns True when a pin was present and removed.
    """
    with _cb()._sessions_lock:
        data = _load_sessions()
        slot = ((data.get(_conversation_id(conv)) or {}).get("backends") or {}).get(backend)
        if not isinstance(slot, dict) or not slot.get("pinned_session"):
            return False
        slot.pop("pinned_session", None)
        _save_sessions(data)
        return True


def unlink_session(conv: Any, backend: str, session_id: str) -> bool:
    """Drop ``session_id`` from ``conv``'s linked ``backend`` sessions.

    A stray session (a sub-agent run, or a session ``adopt`` joined) keeps being
    re-imported by :func:`sync_native` for as long as it stays linked; dropping
    it stops that. When the dropped id was the pointer, the pointer moves back
    to the pinned session (if any) or the newest remaining id. Returns True when
    something was removed.
    """
    session_id = str(session_id or "")
    if not session_id:
        return False
    with _cb()._sessions_lock:
        data = _load_sessions()
        entry = data.get(_conversation_id(conv)) or {}
        slot = (entry.get("backends") or {}).get(backend)
        if not isinstance(slot, dict):
            return False
        before = _native_session_ids(slot)
        if session_id not in before:
            return False
        ids = [sid for sid in before if sid != session_id]
        slot["session_ids"] = ids
        if str(slot.get("session") or "") == session_id:
            pinned = str(slot.get("pinned_session") or "")
            if pinned and pinned != session_id:
                slot["session"] = pinned
            else:
                if pinned == session_id:
                    slot.pop("pinned_session", None)
                slot["session"] = ids[-1] if ids else ""
                slot["native_turns"] = 0
        _save_sessions(data)
        return True


def mark_backend(conv: Any, backend: str, cwd: str = "") -> None:
    """Record that ``backend`` just finished a turn and has seen the log."""
    with _cb()._sessions_lock:
        entry = _entry(conv)
        entry["last_backend"] = backend
        slot = entry["backends"].setdefault(backend, {})
        slot["seen_turn"] = int(entry.get("turns") or 0)
        # Native history up to now is already in the log (this turn wrote it).
        slot["synced"] = slot["updated"] = time.time()
        if cwd:
            slot["cwd"] = _real(cwd)
            entry["folder"] = entry.get("folder") or slot["cwd"]
        _save_sessions(_load_sessions())


#: How many rejected session ids to remember per _cb().conversation/backend.
_OVERSIZED_KEEP = 5


def mark_oversized(conv: Any, backend: str, session_id: str) -> None:
    """Remember a native session the provider rejected as too large.

    A rejected session can never be replayed -- every turn resends the whole
    history -- so future turns must not try it again: they start fresh instead.
    Kept per _cb().conversation/backend and bounded to the most recent few ids.
    """
    if not session_id:
        return
    with _cb()._sessions_lock:
        entry = _entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        ids = [str(x) for x in (slot.get("oversized") or [])
               if str(x) != str(session_id)]
        ids.append(str(session_id))
        slot["oversized"] = ids[-_OVERSIZED_KEEP:]
        slot["updated"] = time.time()
        _save_sessions(_load_sessions())


def is_oversized(conv: Any, backend: str, session_id: str) -> bool:
    """True when ``session_id`` was rejected by the provider as too large."""
    if not session_id:
        return False
    entry = _load_sessions().get(_conversation_id(conv)) or {}
    slot = (entry.get("backends") or {}).get(backend) or {}
    return str(session_id) in {str(x) for x in (slot.get("oversized") or [])}


def native_session_bytes(backend: str, session_id: str) -> int:
    """Best-effort stored size of a native session's messages (-1 = unknown).

    Only OpenCode is measured, from its own SQLite store. Every other backend,
    and every failure, returns -1 so the caller skips the size pre-check rather
    than guess. Read-only: nothing here writes to the backend's database.
    ``FREEDA_OPENCODE_DB`` overrides the path (used by tests).
    """
    if not session_id or backend != "opencode":
        return -1
    db = Path(os.environ.get("FREEDA_OPENCODE_DB")
              or (Path.home() / ".local/share/opencode/opencode.db"))
    try:
        import sqlite3

        uri = Path(db).expanduser().as_uri() + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=1.0)
        try:
            row = con.execute(
                "select coalesce(sum(length(data)), 0) from session_message "
                "where session_id = ?", (str(session_id),)).fetchone()
        finally:
            con.close()
        return int(row[0] or 0) if row else 0
    except Exception:  # noqa: BLE001 - sizing must never break a turn
        return -1


def may_continue_latest(conv: Any) -> bool:
    """Whether OpenCode may ``--continue`` its latest session for ``conv``.

    Only for conversations that predate the registry; a _cb().conversation Freeda
    started itself must never be joined to an unrelated OpenCode session.
    """
    return _conversation_id(conv) not in _load_sessions()


def _unseen(conv: Any, backend: str) -> list[dict[str, Any]]:
    """Log rows written by *other* backends since ``backend`` last ran.

    Rows from ``backend`` itself (including history synced from its native
    session) are skipped: it already has them in its own session.
    """
    entry = _load_sessions().get(_conversation_id(conv)) or {}
    slot = (entry.get("backends") or {}).get(backend) or {}
    seen = int(slot.get("seen_turn") or 0)
    if int(entry.get("turns") or 0) <= seen:
        return []
    return [r for r in _cb().read_turns(conv)[seen:] if r.get("backend") != backend]


def needs_handoff(conv: Any, backend: str) -> bool:
    """True when another backend wrote turns this one has not seen."""
    return bool(_unseen(conv, backend))


