"""Code-mode backend choice (OpenCode, GitHub Copilot or Codex) and the folder lock.

Freeda's code mode can drive either OpenCode (``agent.stream_opencode``) or
GitHub Copilot (:mod:`copilot_agent`). Both edit the project folder selected in
the workspace, so this module also owns one lock per folder: a turn that may
change files holds it, and a second agent asked to work in the same folder
waits instead of editing alongside the first.

Settings live in ``~/.freeda/code_backend.json``::

    {"backend": "opencode" | "copilot" | "codex", "folder": "/abs/path",
     "copilot_model": "", "codex_model": "", "conversation": "c-..."}

Both backends share one Freeda conversation. Each still owns a native session
(OpenCode: an ``opencode run --session`` id; Copilot: an SDK session id), but
``~/.freeda/code_sessions.json`` maps the conversation to each backend's
session and records how much of the conversation each has seen, while every
turn is appended to one canonical log under ``~/.freeda/conversations/``. When
the user switches agents, :func:`handoff_text` replays the missed turns into
the new agent's next prompt, so the conversation continues instead of starting
over.

``FREEDA_CODE_BACKEND`` sets the default backend when nothing is saved.
"""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Iterable, Optional

from freeda_core import inject, session_model

BACKENDS = ("opencode", "copilot", "codex")
SETTINGS = Path(
    os.environ.get("FREEDA_CODE_BACKEND_SETTINGS")
    or (Path.home() / ".freeda" / "code_backend.json")
)

# One canonical log per Freeda conversation, written by *both* code backends,
# and the registry that maps the conversation to each backend's native session.
CONVERSATION_DIR = Path(
    os.environ.get("FREEDA_CONVERSATIONS_DIR")
    or (Path.home() / ".freeda" / "conversations")
)
SESSIONS = Path(
    os.environ.get("FREEDA_CODE_SESSIONS")
    or (Path.home() / ".freeda" / "code_sessions.json")
)
# The pre-registry Copilot-only map, imported once so saved sessions survive.
LEGACY_COPILOT_SESSIONS = Path(
    os.environ.get("FREEDA_COPILOT_SESSIONS")
    or (Path.home() / ".freeda" / "copilot_sessions.json")
)

_lock = threading.RLock()
_cache: Optional[dict[str, Any]] = None
_cache_sig: Optional[tuple[int, int]] = None
LOCK_DIR = Path(os.environ.get("FREEDA_LOCK_DIR") or (Path.home() / ".freeda" / "locks"))


def _file_sig(path: Path) -> Optional[tuple[int, int]]:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


class _SharedLock:
    """A re-entrant thread lock that also holds a file lock while taken.

    Freeda's desktop and the mobile bridge are separate processes writing the
    same JSON files; the file lock keeps their read-modify-write cycles apart.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._depth = 0
        self._fh: Any = None

    def __enter__(self) -> "_SharedLock":
        self._lock.acquire()
        self._depth += 1
        if self._depth == 1:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._fh = open(self._path, "a+")
                fcntl.flock(self._fh, fcntl.LOCK_EX)
            except OSError:
                self._fh = None      # still safe within this process
        return self

    def __exit__(self, *exc: Any) -> None:
        self._depth -= 1
        if self._depth == 0 and self._fh is not None:
            try:
                fcntl.flock(self._fh, fcntl.LOCK_UN)
                self._fh.close()
            except OSError:
                pass
            self._fh = None
        self._lock.release()


_settings_lock = _SharedLock(LOCK_DIR / "code_backend.lock")


def _default_backend() -> str:
    value = os.environ.get("FREEDA_CODE_BACKEND", "opencode").strip().lower()
    return value if value in BACKENDS else "opencode"


def settings() -> dict[str, Any]:
    """A copy of the saved settings, with defaults filled in."""
    global _cache, _cache_sig
    with _lock:
        sig = _file_sig(SETTINGS)
        if _cache is not None and sig != _cache_sig:
            _cache = None    # another Freeda process (the mobile bridge) saved it
        if _cache is None:
            _cache_sig = sig
            data: dict[str, Any] = {}
            try:
                loaded = json.loads(SETTINGS.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
            if data.get("backend") not in BACKENDS:
                data["backend"] = _default_backend()
            data.setdefault("folder", "")
            data.setdefault("copilot_model", "")
            data.setdefault("codex_model", "")
            if not isinstance(data.get("conversations"), dict):
                data["conversations"] = {}
            if not data.get("conversation"):
                # Persist it now, or every restart would start a new conversation.
                data["conversation"] = _new_token()
                _save(data)
            _cache = data
        return dict(_cache)


def _save(data: dict[str, Any]) -> None:
    global _cache_sig
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS)
        _cache_sig = _file_sig(SETTINGS)
    except OSError as exc:
        print(f"[code] could not save settings: {exc}", flush=True)


def update(**changes: Any) -> dict[str, Any]:
    global _cache
    with _settings_lock, _lock:
        data = settings()
        data.update({k: v for k, v in changes.items() if v is not None})
        if data.get("backend") not in BACKENDS:
            data["backend"] = _default_backend()
        _cache = data
        _save(data)
        return dict(data)


def _new_token() -> str:
    return f"c-{int(time.time())}-{secrets.token_hex(3)}"


MAX_FOLDER_CONVERSATIONS = 100


def _fresh_conversation() -> str:
    """A new conversation id, registered so OpenCode won't ``--continue`` into it."""
    token = _new_token()
    with _sessions_lock:
        _entry(token)["created"] = time.time()
        _save_sessions(_load_sessions())
    return token


def _remember_folder(convs: dict[str, Any], folder_path: str, token: str) -> dict[str, Any]:
    convs = {k: v for k, v in convs.items() if k != _real(folder_path)}
    convs[_real(folder_path)] = token
    return dict(list(convs.items())[-MAX_FOLDER_CONVERSATIONS:])


def _folder_conversation(folder_path: str) -> str:
    """The conversation this folder is currently on, or "" when it has none.

    A folder keeps one conversation: the one being used when the selection is
    already this folder, otherwise the one remembered for it.
    """
    path = _real(folder_path)
    if not path:
        return ""
    current = settings()
    if _real(str(current.get("folder") or "")) == path:
        return str(current.get("conversation") or "")
    return str((current.get("conversations") or {}).get(path) or "")


def backend() -> str:
    return settings()["backend"]


def set_backend(name: str) -> str:
    name = str(name or "").strip().lower()
    if name not in BACKENDS:
        raise ValueError(f"unknown code backend: {name!r}")
    return update(backend=name)["backend"]


def folder() -> str:
    """The selected project folder, or "" when none is set (or it vanished)."""
    path = str(settings().get("folder") or "")
    return path if path and os.path.isdir(path) else ""


def set_folder(path: str) -> str:
    path = os.path.realpath(os.path.expanduser(str(path or "").strip())) if path else ""
    if path and not os.path.isdir(path):
        raise ValueError(f"not a folder: {path}")
    current = settings()
    old = str(current.get("folder") or "")
    if _real(path) == _real(old):
        return update(folder=path)["folder"]
    # A different project is a different conversation, so neither backend's
    # native session nor the log leaks across folders. Each folder keeps its
    # own conversation, so switching back picks up where it left off.
    convs = _remember_folder(dict(current.get("conversations") or {}), old,
                             str(current["conversation"]))
    token = str(convs.get(_real(path)) or "") or _fresh_conversation()
    convs = _remember_folder(convs, path, token)
    return update(folder=path, conversation=token, conversations=convs)["folder"]


def workdir() -> str:
    """Where a code-mode turn runs: the selected folder, else Freeda's cwd."""
    return folder() or os.getcwd()


def conversation() -> str:
    """The id of the Freeda conversation that code turns belong to."""
    return str(settings()["conversation"])


def new_conversation() -> str:
    """Start a new Freeda conversation (the "New session" button)."""
    current = settings()
    token = _fresh_conversation()
    convs = _remember_folder(dict(current.get("conversations") or {}),
                             str(current.get("folder") or ""), token)
    return str(update(conversation=token, conversations=convs)["conversation"])


# ---------------------------------------------------------------------------
# One conversation shared by both code backends
# ---------------------------------------------------------------------------
# OpenCode and Copilot keep separate native sessions, but they write to the
# same Freeda conversation: a registry maps the conversation id to each
# backend's session, and a canonical log records every turn. On a backend
# switch the new backend is handed the turns it has not seen yet.
_sessions_lock = _SharedLock(LOCK_DIR / "code_sessions.lock")
_sessions_cache: Optional[dict[str, Any]] = None
_sessions_sig: Optional[tuple[int, int]] = None


def _conversation_id(conv: Any = None) -> str:
    return str(conv or conversation())


def _real(path: str) -> str:
    return os.path.realpath(path) if path else ""


def _migrate_legacy(data: dict[str, Any]) -> None:
    """Fold the old Copilot-only map into the shared registry (idempotent)."""
    try:
        legacy = json.loads(LEGACY_COPILOT_SESSIONS.read_text(encoding="utf-8"))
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
    the entry's one segment. Never touches a conversation log.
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
    global _sessions_cache, _sessions_sig
    with _sessions_lock:
        sig = _file_sig(SESSIONS)
        if _sessions_cache is not None and sig != _sessions_sig:
            _sessions_cache = None
        if _sessions_cache is None:
            _sessions_sig = sig
            data: dict[str, Any] = {}
            try:
                loaded = json.loads(SESSIONS.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                pass
            _migrate_legacy(data)
            if _backfill_model(data):
                _save_sessions(data)
            _sessions_cache = data
        return _sessions_cache


def _save_sessions(data: dict[str, Any]) -> None:
    global _sessions_sig
    try:
        SESSIONS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SESSIONS.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SESSIONS)
        _sessions_sig = _file_sig(SESSIONS)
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
    """All native sessions ever associated with one backend conversation."""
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
    """All native sessions ``backend`` has linked to this conversation."""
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
    return sum(1 for r in read_turns(conv)
               if r.get("backend") == backend and r.get("role") == "user")


def link_session(conv: Any, backend: str, session_id: str, cwd: str = "") -> None:
    """Remember ``backend``'s native session id for ``conv``.

    The **first** id a conversation's backend gets is pinned, so a later turn
    that reports a *different* id (an in-flight turn, a stray subagent child, or
    a session ``adopt`` joined) cannot move the pointer off the session this
    conversation is on. Only a deliberate switch --
    :func:`set_backend_session` (the reader opening another session), or the
    OpenCode adapter's rotation / stale-session retry -- moves a pin.
    """
    if not session_id:
        return
    with _sessions_lock:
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
    session the conversation is on.
    """
    if not session_id:
        return
    with _sessions_lock:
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
    the supported way to return a conversation to an already-linked session.
    Returns the session now in use ("" when ``session_id`` is empty).
    """
    session_id = str(session_id or "")
    if not session_id:
        return ""
    with _sessions_lock:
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
    with _sessions_lock:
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
    with _sessions_lock:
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
    with _sessions_lock:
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


#: How many rejected session ids to remember per conversation/backend.
_OVERSIZED_KEEP = 5


def mark_oversized(conv: Any, backend: str, session_id: str) -> None:
    """Remember a native session the provider rejected as too large.

    A rejected session can never be replayed -- every turn resends the whole
    history -- so future turns must not try it again: they start fresh instead.
    Kept per conversation/backend and bounded to the most recent few ids.
    """
    if not session_id:
        return
    with _sessions_lock:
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

    Only for conversations that predate the registry; a conversation Freeda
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
    return [r for r in read_turns(conv)[seen:] if r.get("backend") != backend]


def needs_handoff(conv: Any, backend: str) -> bool:
    """True when another backend wrote turns this one has not seen."""
    return bool(_unseen(conv, backend))


def _log_path(conv: Any) -> Path:
    safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                   for c in _conversation_id(conv))
    return CONVERSATION_DIR / f"{safe}.jsonl"


def append_turn(conv: Any, backend: str, role: str, content: str,
                *, tools: Optional[list[str]] = None, model: str = "",
                ts: Optional[float] = None, reasoning: str = "",
                blocks: Optional[list[dict[str, Any]]] = None,
                prompt_details: Optional[dict[str, Any]] = None) -> int:
    """Append one message to the conversation's canonical log; return its index."""
    text = str(content or "").strip()
    if role == "user":
        # The canonical log is what the owner reads back and what a hand-off
        # replays; injected context belongs to one turn, never the record.
        text = inject.request(text)
    if not text:
        return 0
    with _sessions_lock:
        entry = _entry(conv)
        path = _log_path(conv)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            record: dict[str, Any] = {
                "ts": float(ts) if ts else time.time(), "backend": backend,
                "role": role, "content": text,
            }
            if tools:
                record["tools"] = list(tools)
            if model:
                record["model"] = str(model)
            if str(reasoning or "").strip():
                record["reasoning"] = str(reasoning).strip()
            if blocks:
                record["blocks"] = blocks
            if role == "user" and isinstance(prompt_details, dict):
                record["prompt_details"] = {
                    "system_prompt": str(prompt_details.get("system_prompt") or ""),
                    "system_label": str(prompt_details.get("system_label") or "Effective system prompt"),
                    "system_note": str(prompt_details.get("system_note") or ""),
                    "injected_prompt": str(prompt_details.get("injected_prompt") or ""),
                    "injected_note": str(prompt_details.get("injected_note") or ""),
                    "native_recovery_checked": bool(prompt_details.get("native_recovery_checked")),
                }
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[code] could not append conversation log: {exc}", flush=True)
            return 0
        entry["turns"] = int(entry.get("turns") or 0) + 1
        _save_sessions(_load_sessions())
        return int(entry["turns"])


def read_turns(conv: Any) -> list[dict[str, Any]]:
    """Every message in the conversation's canonical log, oldest first."""
    rows: list[dict[str, Any]] = []
    try:
        text = _log_path(conv).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("content"):
            if str(row.get("role") or "") == "user":
                # A turn written before injected blocks were stripped from the
                # record still carries them; hide that on every read.
                row = dict(row)
                row["content"] = inject.request(str(row["content"]))
                if not row["content"]:
                    continue
            rows.append(row)
    return rows


def set_prompt_details(conv: Any, backend: str, content: str,
                       details: dict[str, Any]) -> bool:
    """Attach captured prompt text to the newest matching user row."""
    path = _log_path(conv)
    with _sessions_lock:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            rows = [json.loads(line) for line in lines if line.strip()]
            candidates = [i for i, row in enumerate(rows)
                          if row.get("role") == "user"
                          and row.get("backend") == backend
                          and row.get("content") == inject.request(str(content or "").strip())]
            target = candidates[-1] if candidates else None
            if target is None:
                return False
            rows[target]["prompt_details"] = {
                "system_prompt": str(details.get("system_prompt") or ""),
                "system_label": str(details.get("system_label") or "Effective system prompt"),
                "system_note": str(details.get("system_note") or ""),
                "injected_prompt": str(details.get("injected_prompt") or ""),
                "injected_note": str(details.get("injected_note") or ""),
                "native_recovery_checked": bool(details.get("native_recovery_checked")),
            }
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
            tmp.replace(path)
            return True
        except (OSError, ValueError, TypeError):
            return False


def backfill_prompt_details(conv: Any, *, native_checked: bool = False) -> int:
    """Mark legacy user rows whose exact prompt provenance was not retained.

    Native provider prompts are recovered by the caller first. This pass makes
    the remaining historical gaps explicit and durable without inventing a
    system prompt or claiming that no context was injected.
    """
    path = _log_path(conv)
    changed = 0
    with _sessions_lock:
        try:
            rows = [json.loads(line) for line in
                    path.read_text(encoding="utf-8", errors="replace").splitlines()
                    if line.strip()]
            for row in rows:
                if row.get("role") != "user":
                    continue
                detail = row.get("prompt_details")
                if not isinstance(detail, dict):
                    detail = {
                        "system_prompt": "",
                        "system_label": "System prompt",
                        "system_note": "The effective system prompt was not saved for this earlier turn.",
                        "injected_prompt": "",
                        "injected_note": "No injection record was saved for this earlier turn.",
                    }
                    row["prompt_details"] = detail
                    changed += 1
                if native_checked and not detail.get("native_recovery_checked"):
                    detail["native_recovery_checked"] = True
                    changed += 1
            if changed:
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n"
                                                for row in rows), encoding="utf-8")
                tmp.replace(path)
        except (OSError, ValueError, TypeError):
            return 0
    return changed


def prune_turns(conv: Any, indices: Iterable[int], *,
                backup: bool = True) -> dict[str, Any]:
    """Remove raw log rows at 0-based ``indices`` and re-number the entry.

    The canonical log is the record the owner reads back and a hand-off replays,
    and a stray session's turns are unwanted history rather than messages the
    reader meant to send. Removal is destructive, so a timestamped ``.bak`` copy
    of the log is written first (unless ``backup=False``) and the registry's
    ``turns`` count is set to what remains. Returns
    ``{"removed", "kept", "backup"}``.
    """
    conv_id = _conversation_id(conv)
    path = _log_path(conv_id)
    drop = {int(index) for index in indices if int(index) >= 0}
    with _sessions_lock:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {"removed": 0, "kept": 0, "backup": ""}
        lines = text.splitlines()
        kept = [line for index, line in enumerate(lines) if index not in drop]
        removed = len(lines) - len(kept)
        backup_path = ""
        if removed and backup:
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
            candidate = path.with_name(f"{path.name}.{stamp}.bak")
            try:
                candidate.write_text(text, encoding="utf-8")
                backup_path = str(candidate)
            except OSError:
                backup_path = ""
        if removed:
            try:
                path.write_text("\n".join(kept) + ("\n" if kept else ""),
                                encoding="utf-8")
            except OSError:
                return {"removed": 0, "kept": len(lines), "backup": backup_path}
            entry = _entry(conv_id)
            entry["turns"] = len(read_turns(conv_id))
            _save_sessions(_load_sessions())
        return {"removed": removed, "kept": len(kept), "backup": backup_path}


_HANDOFF_USER_CHARS = 1500
_HANDOFF_REPLY_CHARS = 1000


def handoff(conv: Any, backend: str, *, full: bool = False,
            max_chars: int = 6000) -> tuple[str, int, list[str]]:
    """Turns ``backend`` has not seen: ``(text, count, other backends)``.

    ``full`` replays the whole log, for when ``backend`` starts a fresh native
    session (first use, or its old session could not be resumed).
    """
    if full:
        rows = read_turns(conv)
        header = ("Here is this Freeda conversation so far (it may have run on "
                  "another agent or an earlier session); continue from it:")
    else:
        rows = _unseen(conv, backend)
        header = ("The user switched code agents. Here is the part of this same "
                  "Freeda conversation that happened on another agent:")
    if not rows:
        return "", 0, []
    origins = sorted({str(r.get("backend") or "freeda") for r in rows} - {backend})
    # Newest first, whole messages only: long replies are clipped so a few
    # walls of text can't crowd out the recent exchange.
    lines: list[str] = []
    used = 0
    for row in reversed(rows):
        role = str(row.get("role") or "")
        if role not in {"user", "assistant", "compaction"}:
            continue
        who = {"user": "User", "assistant": "Assistant",
               "compaction": "OpenCode context summary"}[role]
        origin = row.get("backend") or "freeda"
        body = str(row["content"]).strip()
        if who == "User":
            body = user_request(body)   # logs written before sync unwrapped prompts
            if not body:
                continue
        cap = _HANDOFF_USER_CHARS if who == "User" else _HANDOFF_REPLY_CHARS
        if len(body) > cap:
            body = body[:cap].rstrip() + " … [clipped]"
        line = f"[{who} · {origin}]\n{body}"
        if lines and used + len(line) > max_chars:
            lines.append("… earlier turns omitted …")
            break
        lines.append(line)
        used += len(line) + 2
    return f"{header}\n\n" + "\n\n".join(reversed(lines)), len(rows), origins


def handoff_text(conv: Any, backend: str, *, full: bool = False,
                 max_chars: int = 6000) -> str:
    return handoff(conv, backend, full=full, max_chars=max_chars)[0]


def handoff_notice(count: int, origins: list[str], full: bool) -> dict[str, str]:
    """The transcript chip shown when a backend is caught up on missed turns."""
    names = {"opencode": "OpenCode", "copilot": "Copilot", "codex": "Codex"}
    where = " and ".join(names.get(o, o.title()) for o in origins) or "earlier turns"
    label = f"Caught up from {where}" if origins or not full else "Restored conversation context"
    return {"tone": "info", "icon": "history", "label": label,
            "detail": f"{count} message{'s' if count != 1 else ''} replayed"}


# ---------------------------------------------------------------------------
# Opening a native session from the project browser
# ---------------------------------------------------------------------------
def conversation_for(backend: str, session_id: str) -> str:
    """The Freeda conversation that owns ``backend``'s native session (or "")."""
    if not session_id:
        return ""
    best, newest = "", -1.0
    with _sessions_lock:
        for conv, entry in _load_sessions().items():
            slot = ((entry or {}).get("backends") or {}).get(backend) or {}
            if session_id in _native_session_ids(slot):
                stamp = float(slot.get("updated") or 0)
                if stamp > newest:
                    best, newest = conv, stamp
    return best


def adopt(backend: str, session_id: str, folder_path: str = "") -> tuple[str, bool]:
    """Make the conversation owning ``session_id`` current: ``(conv, created)``.

    The next code turn, on either backend, then continues that session instead
    of whatever the folder last used. A session Freeda has never seen (started
    in OpenCode itself, or before the registry) joins the folder's current
    conversation rather than minting a new one, so resuming a stray session
    continues where the reader already is. ``created`` is True only when the
    folder had no conversation to join.
    """
    folder_path = _real(os.path.expanduser(folder_path)) if folder_path else ""
    if folder_path and not os.path.isdir(folder_path):
        folder_path = ""
    conv = conversation_for(backend, session_id)
    if conv:
        adopt_conversation(conv, folder_path)
        return conv, False
    conv = _folder_conversation(folder_path)
    created = not conv
    if created:
        conv = _fresh_conversation()
    # A deliberate switch: the reader opened this session, so it also moves the
    # pin (a plain link would be ignored once the conversation has one).
    set_backend_session(conv, backend, session_id, folder_path)
    adopt_conversation(conv, folder_path)
    return conv, created


def adopt_conversation(conv: str, folder_path: str = "") -> str:
    """Make ``conv`` the current conversation (for ``folder_path`` if given)."""
    folder_path = _real(os.path.expanduser(folder_path)) if folder_path else ""
    if folder_path and not os.path.isdir(folder_path):
        folder_path = ""
    current = settings()
    old_folder = str(current.get("folder") or "")
    convs = dict(current.get("conversations") or {})
    if old_folder and _real(old_folder) != (folder_path or _real(old_folder)):
        convs = _remember_folder(convs, old_folder, str(current["conversation"]))
    target = folder_path or old_folder
    if target:
        convs = _remember_folder(convs, target, conv)
    changes: dict[str, Any] = {"conversation": conv, "conversations": convs}
    if folder_path:
        changes["folder"] = folder_path
    update(**changes)
    return conv


_HANDOFF_HEADERS = (
    "Here is this Freeda conversation so far",
    "The user switched code agents. Here is the part",
)
_SENT_PROMPTS_KEPT = 50


def _prompt_key(text: str) -> str:
    text = str(text or "").strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        text = text[1:-1].strip()   # some OpenCode builds store the argv quoted
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]


def remember_prompt(conv: Any, backend: str, prompt: str, user_text: str) -> None:
    """Note that ``prompt`` sent to ``backend`` carried the request ``user_text``.

    The native session stores the whole prompt (system text, handoff, request);
    ``sync_native`` uses this to log just the request.
    """
    if not prompt or not user_text:
        return
    with _sessions_lock:
        slot = _entry(conv)["backends"].setdefault(backend, {})
        sent = dict(slot.get("prompts") or {})
        sent[_prompt_key(prompt)] = str(user_text).strip()
        slot["prompts"] = dict(list(sent.items())[-_SENT_PROMPTS_KEPT:])
        _save_sessions(_load_sessions())


def user_request(text: str, sent: Optional[dict[str, str]] = None) -> str:
    """The user's own words in a prompt Freeda may have wrapped ("" if lost).

    A known prompt maps to its recorded request. Otherwise leading "You are
    Freeda…" system paragraphs are dropped; a prompt that also carried a
    replayed handoff can't be split reliably, so it yields "" rather than
    nesting old history into the log. Appended retrieval/working blocks and a
    leading hand-over are also removed: they are injected context, not the
    owner's words.
    """
    raw = str(text or "").strip()
    if sent:
        known = sent.get(_prompt_key(raw))
        if known:
            return inject.request(known)
    body = raw[1:-1].strip() if len(raw) > 1 and raw[0] == raw[-1] == '"' else raw
    if not body.startswith("You are Freeda"):
        return inject.request(raw)
    if any(h in body for h in _HANDOFF_HEADERS):
        return ""
    paras = body.split("\n\n")
    while paras and paras[0].startswith("You are Freeda"):
        paras.pop(0)
    return inject.request("\n\n".join(paras).strip())


def sync_native(conv: Any, backend: str, rows: list[dict[str, Any]]) -> int:
    """Append native-session turns the log does not have yet; return how many.

    ``rows`` are ``{"role", "content", "ts"}`` oldest first (``ts`` in
    seconds), e.g. OpenCode turns typed in its own TUI. A per-backend
    ``synced`` mark makes this idempotent; Freeda's own turns advance it.
    """
    with _sessions_lock:
        entry = _entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        if "synced" in slot:
            mark = float(slot.get("synced") or 0)
        else:
            # Older registries: everything up to this backend's last logged
            # turn is already in the log.
            mark = max((float(r.get("ts") or 0) for r in read_turns(conv)
                        if r.get("backend") == backend), default=0.0)
        sent = slot.get("prompts") or {}
        fresh = []
        for r in rows:
            if float(r.get("ts") or 0) <= mark:
                continue
            content = str(r.get("content") or "").strip()
            if r.get("role") == "user":
                content = user_request(content, sent)
            if content:
                fresh.append({**r, "content": content})
        for row in fresh:
            append_turn(conv, backend, str(row.get("role") or "assistant"),
                        str(row["content"]), ts=float(row["ts"]),
                        model=str(row.get("model") or ""))
        if rows:
            slot["synced"] = max([mark] + [float(r.get("ts") or 0) for r in rows])
        if fresh and not entry.get("last_backend"):
            entry["last_backend"] = backend
        _save_sessions(_load_sessions())
        return len(fresh)


def conversations_in(folder_path: str) -> list[dict[str, Any]]:
    """All saved Code conversations in ``folder_path``, regardless of backend."""
    target = _real(os.path.expanduser(folder_path)) if folder_path else ""
    if not target:
        return []
    principal = _principal_id()
    out = []
    with _sessions_lock:
        items = list(_load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        # Phase 3: a hidden or foreign session is never listed, even though its
        # log stays on disk and stays available to the archive.
        if session_model.is_hidden(entry):
            continue
        if session_model.principal_of(entry) != principal:
            continue
        backends = entry.get("backends") or {}
        turns = read_turns(conv)
        if not turns:
            continue
        cwds = {_real(entry.get("folder") or "")} | {
            str(slot.get("cwd") or "") for slot in backends.values() if isinstance(slot, dict)}
        if target not in cwds:
            continue
        updated = max([float((slot or {}).get("updated") or 0) for slot in backends.values()]
                      + [float(t.get("ts") or 0) for t in turns]
                      + [float(entry.get("created") or 0)])
        turn_backends = {str(t.get("backend") or "") for t in turns if t.get("backend")}
        turn_backends.update(b for b, slot in backends.items() if _native_session_ids(slot))
        out.append({"conversation": conv, "updated": updated,
                    "title": str(entry.get("title") or "").strip(),
                    "backends": sorted(turn_backends),
                    "session_ids": {b: _native_session_ids(slot)
                                    for b, slot in backends.items()
                                    if _native_session_ids(slot)},
                    "turns": int(entry.get("turns") or 0)})
    out.sort(key=lambda row: row["updated"], reverse=True)
    return out


def record(conv: Any) -> dict[str, Any]:
    """The registry entry for a conversation id (``{}`` when unknown)."""
    with _sessions_lock:
        entry = _load_sessions().get(_conversation_id(conv))
    return dict(entry) if isinstance(entry, dict) else {}


def patch(conv: Any, **fields: Any) -> dict[str, Any]:
    """Merge ``fields`` into one registry entry and save; return the new entry.

    Phase 5's counterpart to :func:`freeda_sessions.patch`: segments, active
    segment, compaction records, pinned items and the pending hand-over live on
    the same entry. Saved atomically by :func:`_save_sessions`.
    """
    with _sessions_lock:
        data = _load_sessions()
        entry = data.setdefault(_conversation_id(conv), {})
        entry.update(fields)
        entry.setdefault("created", time.time())
        _save_sessions(data)
        return dict(entry)


def mark_internal(conv: Any) -> dict[str, Any]:
    """Mark a conversation ``internal`` so it never lists or gets ``--continue``d.

    A code sub-agent run gets its own conversation here: the adapter links the
    session it ran in at end of turn, and routing that to an internal
    conversation keeps the project's own conversation unpoisoned (and out of the
    project browser). ``is_hidden`` drops internal rows from every listing, and
    an existing entry also stops :func:`may_continue_latest` from joining an
    unrelated OpenCode session.
    """
    return patch(conv, kind=session_model.KIND_INTERNAL)


#: Longest stored project-session title, matching the first-prompt fallback.
TITLE_MAX = 80


def clean_title(title: str) -> str:
    """Collapse whitespace and cap a project-session title."""
    return " ".join(str(title or "").split())[:TITLE_MAX]


def set_title(conv: Any, title: str) -> str:
    """Name a project conversation; the sidebar prefers this over its first prompt.

    An empty (or whitespace-only) title clears the stored name so the listing
    falls back to the first user turn again. Returns the stored title.
    """
    cleaned = clean_title(title)
    patch(conv, title=cleaned)
    return cleaned


def all_conversation_ids(*, include_hidden: bool = False,
                         principal: Optional[str] = None) -> list[str]:
    """Every conversation id the given principal owns, newest first.

    Phase 4's archive recalls hidden sessions (sub-agent runs), so callers pass
    ``include_hidden=True``; the workspace still hides them via
    :func:`conversations_in`. The log must exist to be recalled.
    """
    pid = str(principal or _principal_id())
    out: list[tuple[float, str]] = []
    with _sessions_lock:
        items = list(_load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        if not include_hidden and session_model.is_hidden(entry):
            continue
        if session_model.principal_of(entry) != pid:
            continue
        if not read_turns(conv):
            continue
        updated = max([float((slot or {}).get("updated") or 0)
                       for slot in (entry.get("backends") or {}).values()]
                      + [float(entry.get("created") or 0)])
        out.append((updated, conv))
    out.sort(reverse=True)
    return [conv for _, conv in out]


def conversation_ids_in(folder_path: str, *,
                        include_hidden: bool = False,
                        principal: Optional[str] = None) -> list[str]:
    """Conversation ids tied to one code folder, including hidden ones."""
    target = _real(os.path.expanduser(folder_path)) if folder_path else ""
    if not target:
        return []
    pid = str(principal or _principal_id())
    out: list[tuple[float, str]] = []
    with _sessions_lock:
        items = list(_load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        if not include_hidden and session_model.is_hidden(entry):
            continue
        if session_model.principal_of(entry) != pid:
            continue
        if not read_turns(conv):
            continue
        cwds = {_real(entry.get("folder") or "")} | {
            str(slot.get("cwd") or "") for slot in (entry.get("backends") or {}).values()
            if isinstance(slot, dict)}
        if target not in cwds:
            continue
        updated = max([float((slot or {}).get("updated") or 0)
                       for slot in (entry.get("backends") or {}).values()]
                      + [float(entry.get("created") or 0)])
        out.append((updated, conv))
    out.sort(reverse=True)
    return [conv for _, conv in out]


def delete_conversation(conv: str) -> bool:
    """Forget a conversation and its log (native sessions are left alone)."""
    conv = str(conv or "")
    with _sessions_lock:
        data = _load_sessions()
        if conv not in data:
            return False
        data.pop(conv, None)
        _save_sessions(data)
    try:
        _log_path(conv).unlink()
    except OSError:
        pass
    current = settings()
    convs = {k: v for k, v in dict(current.get("conversations") or {}).items() if v != conv}
    changes: dict[str, Any] = {"conversations": convs}
    if str(current.get("conversation")) == conv:
        changes["conversation"] = _fresh_conversation()
        if current.get("folder"):
            changes["conversations"] = _remember_folder(convs, str(current["folder"]),
                                                        changes["conversation"])
    update(**changes)
    return True


# ---------------------------------------------------------------------------
# One writer per folder
# ---------------------------------------------------------------------------
_folder_locks: dict[str, threading.Lock] = {}
_holders: dict[str, str] = {}


def _key(path: str) -> str:
    return os.path.realpath(path or os.getcwd())


def holder(path: str) -> str:
    """Which backend is working in ``path`` right now ("" if none)."""
    with _lock:
        return _holders.get(_key(path), "")


@contextlib.asynccontextmanager
async def hold(path: str, owner: str,
               on_wait: Optional[Callable[[str], None]] = None) -> AsyncIterator[None]:
    """Hold the folder's lock for one agent turn.

    Polls rather than blocking a thread so a cancelled turn never leaves a
    stray acquire behind. ``on_wait(other_owner)`` is called once if the
    folder is busy.
    """
    key = _key(path)
    with _lock:
        lock = _folder_locks.setdefault(key, threading.Lock())
    told = False
    shared = None
    while True:
        if lock.acquire(blocking=False):
            shared = _try_folder_file_lock(key, owner)
            if shared is not False:
                break
            lock.release()
        if not told and on_wait is not None:
            told = True
            try:
                on_wait(holder(key) or _file_holder(key) or "another agent")
            except Exception:
                pass
        await asyncio.sleep(0.25)
    with _lock:
        _holders[key] = owner
    try:
        yield
    finally:
        with _lock:
            _holders.pop(key, None)
        if shared is not None:
            try:
                fcntl.flock(shared, fcntl.LOCK_UN)
                shared.close()
            except OSError:
                pass
        lock.release()


def _folder_lock_path(key: str) -> Path:
    return LOCK_DIR / f"folder-{hashlib.sha1(key.encode()).hexdigest()[:16]}.lock"


def _try_folder_file_lock(key: str, owner: str) -> Any:
    """The folder's cross-process lock: an open file, False if busy, None if unusable.

    The desktop and the mobile bridge are separate processes, so the thread
    lock alone would let both edit one folder at once.
    """
    try:
        path = _folder_lock_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a+")
    except OSError:
        return None
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return False
    except OSError:
        fh.close()
        return None
    fh.seek(0)
    fh.truncate()
    fh.write(owner)
    fh.flush()
    return fh


def _file_holder(key: str) -> str:
    try:
        return _folder_lock_path(key).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
