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
_sessions_lock = _SharedLock(LOCK_DIR / "code_sessions.lock")
_sessions_cache: Optional[dict[str, Any]] = None
_sessions_sig: Optional[tuple[int, int]] = None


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
    with _facade()._sessions_lock:
        _facade()._entry(token)["created"] = time.time()
        _facade()._save_sessions(_facade()._load_sessions())
    return token


def _remember_folder(convs: dict[str, Any], folder_path: str, token: str) -> dict[str, Any]:
    convs = {k: v for k, v in convs.items() if k != _facade()._real(folder_path)}
    convs[_facade()._real(folder_path)] = token
    return dict(list(convs.items())[-MAX_FOLDER_CONVERSATIONS:])


def _folder_conversation(folder_path: str) -> str:
    """The conversation this folder is currently on, or "" when it has none.

    A folder keeps one conversation: the one being used when the selection is
    already this folder, otherwise the one remembered for it.
    """
    path = _facade()._real(folder_path)
    if not path:
        return ""
    current = settings()
    if _facade()._real(str(current.get("folder") or "")) == path:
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
    if _facade()._real(path) == _facade()._real(old):
        return update(folder=path)["folder"]
    # A different project is a different conversation, so neither backend's
    # native session nor the log leaks across folders. Each folder keeps its
    # own conversation, so switching back picks up where it left off.
    convs = _remember_folder(dict(current.get("conversations") or {}), old,
                             str(current["conversation"]))
    token = str(convs.get(_facade()._real(path)) or "") or _fresh_conversation()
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
# Opening a native session from the project browser
# ---------------------------------------------------------------------------
def conversation_for(backend: str, session_id: str) -> str:
    """The Freeda conversation that owns ``backend``'s native session (or "")."""
    if not session_id:
        return ""
    best, newest = "", -1.0
    with _facade()._sessions_lock:
        for conv, entry in _facade()._load_sessions().items():
            slot = ((entry or {}).get("backends") or {}).get(backend) or {}
            if session_id in _facade()._native_session_ids(slot):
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
    folder_path = _facade()._real(os.path.expanduser(folder_path)) if folder_path else ""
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
    _facade().set_backend_session(conv, backend, session_id, folder_path)
    adopt_conversation(conv, folder_path)
    return conv, created


def adopt_conversation(conv: str, folder_path: str = "") -> str:
    """Make ``conv`` the current conversation (for ``folder_path`` if given)."""
    folder_path = _facade()._real(os.path.expanduser(folder_path)) if folder_path else ""
    if folder_path and not os.path.isdir(folder_path):
        folder_path = ""
    current = settings()
    old_folder = str(current.get("folder") or "")
    convs = dict(current.get("conversations") or {})
    if old_folder and _facade()._real(old_folder) != (folder_path or _facade()._real(old_folder)):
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
    with _facade()._sessions_lock:
        slot = _facade()._entry(conv)["backends"].setdefault(backend, {})
        sent = dict(slot.get("prompts") or {})
        sent[_prompt_key(prompt)] = str(user_text).strip()
        slot["prompts"] = dict(list(sent.items())[-_SENT_PROMPTS_KEPT:])
        _facade()._save_sessions(_facade()._load_sessions())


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
    with _facade()._sessions_lock:
        entry = _facade()._entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        if "synced" in slot:
            mark = float(slot.get("synced") or 0)
        else:
            # Older registries: everything up to this backend's last logged
            # turn is already in the log.
            mark = max((float(r.get("ts") or 0) for r in _facade().read_turns(conv)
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
            _facade().append_turn(conv, backend, str(row.get("role") or "assistant"),
                        str(row["content"]), ts=float(row["ts"]),
                        model=str(row.get("model") or ""))
        if rows:
            slot["synced"] = max([mark] + [float(r.get("ts") or 0) for r in rows])
        if fresh and not entry.get("last_backend"):
            entry["last_backend"] = backend
        _facade()._save_sessions(_facade()._load_sessions())
        return len(fresh)


def conversations_in(folder_path: str) -> list[dict[str, Any]]:
    """All saved Code conversations in ``folder_path``, regardless of backend."""
    target = _facade()._real(os.path.expanduser(folder_path)) if folder_path else ""
    if not target:
        return []
    principal = _facade()._principal_id()
    out = []
    with _facade()._sessions_lock:
        items = list(_facade()._load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        # Phase 3: a hidden or foreign session is never listed, even though its
        # log stays on disk and stays available to the archive.
        if session_model.is_hidden(entry):
            continue
        if session_model.principal_of(entry) != principal:
            continue
        backends = entry.get("backends") or {}
        turns = _facade().read_turns(conv)
        if not turns:
            continue
        cwds = {_facade()._real(entry.get("folder") or "")} | {
            str(slot.get("cwd") or "") for slot in backends.values() if isinstance(slot, dict)}
        if target not in cwds:
            continue
        updated = max([float((slot or {}).get("updated") or 0) for slot in backends.values()]
                      + [float(t.get("ts") or 0) for t in turns]
                      + [float(entry.get("created") or 0)])
        turn_backends = {str(t.get("backend") or "") for t in turns if t.get("backend")}
        turn_backends.update(b for b, slot in backends.items() if _facade()._native_session_ids(slot))
        out.append({"conversation": conv, "updated": updated,
                    "title": str(entry.get("title") or "").strip(),
                    "backends": sorted(turn_backends),
                    "session_ids": {b: _facade()._native_session_ids(slot)
                                    for b, slot in backends.items()
                                    if _facade()._native_session_ids(slot)},
                    "turns": int(entry.get("turns") or 0)})
    out.sort(key=lambda row: row["updated"], reverse=True)
    return out


def record(conv: Any) -> dict[str, Any]:
    """The registry entry for a conversation id (``{}`` when unknown)."""
    with _facade()._sessions_lock:
        entry = _facade()._load_sessions().get(_facade()._conversation_id(conv))
    return dict(entry) if isinstance(entry, dict) else {}


def patch(conv: Any, **fields: Any) -> dict[str, Any]:
    """Merge ``fields`` into one registry entry and save; return the new entry.

    Phase 5's counterpart to :func:`freeda_sessions.patch`: segments, active
    segment, compaction records, pinned items and the pending hand-over live on
    the same entry. Saved atomically by :func:`_facade()._save_sessions`.
    """
    with _facade()._sessions_lock:
        data = _facade()._load_sessions()
        entry = data.setdefault(_facade()._conversation_id(conv), {})
        entry.update(fields)
        entry.setdefault("created", time.time())
        _facade()._save_sessions(data)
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
    pid = str(principal or _facade()._principal_id())
    out: list[tuple[float, str]] = []
    with _facade()._sessions_lock:
        items = list(_facade()._load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        if not include_hidden and session_model.is_hidden(entry):
            continue
        if session_model.principal_of(entry) != pid:
            continue
        if not _facade().read_turns(conv):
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
    target = _facade()._real(os.path.expanduser(folder_path)) if folder_path else ""
    if not target:
        return []
    pid = str(principal or _facade()._principal_id())
    out: list[tuple[float, str]] = []
    with _facade()._sessions_lock:
        items = list(_facade()._load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        if not include_hidden and session_model.is_hidden(entry):
            continue
        if session_model.principal_of(entry) != pid:
            continue
        if not _facade().read_turns(conv):
            continue
        cwds = {_facade()._real(entry.get("folder") or "")} | {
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
    with _facade()._sessions_lock:
        data = _facade()._load_sessions()
        if conv not in data:
            return False
        data.pop(conv, None)
        _facade()._save_sessions(data)
    try:
        _facade()._log_path(conv).unlink()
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



# Re-exported lazily (PEP 562): the leaves reach settings and helpers back in
# this module, so top-level imports here would circularly break a direct leaf
# import.
_LEAF_NAMES = {'_folder_locks': 'freeda_app.runtime.code_backend_locks', '_holders': 'freeda_app.runtime.code_backend_locks', '_HANDOFF_REPLY_CHARS': 'freeda_app.runtime.code_backend_journal', '_HANDOFF_USER_CHARS': 'freeda_app.runtime.code_backend_journal', '_OVERSIZED_KEEP': 'freeda_app.runtime.code_backend_sessions', '_backfill_model': 'freeda_app.runtime.code_backend_sessions', '_conversation_id': 'freeda_app.runtime.code_backend_sessions', '_entry': 'freeda_app.runtime.code_backend_sessions', '_load_sessions': 'freeda_app.runtime.code_backend_sessions', '_log_path': 'freeda_app.runtime.code_backend_journal', '_migrate_legacy': 'freeda_app.runtime.code_backend_sessions', '_native_session_ids': 'freeda_app.runtime.code_backend_sessions', '_principal_id': 'freeda_app.runtime.code_backend_sessions', '_real': 'freeda_app.runtime.code_backend_sessions', '_save_sessions': 'freeda_app.runtime.code_backend_sessions', '_unseen': 'freeda_app.runtime.code_backend_sessions', 'append_turn': 'freeda_app.runtime.code_backend_journal', 'backfill_prompt_details': 'freeda_app.runtime.code_backend_journal', 'handoff': 'freeda_app.runtime.code_backend_journal', 'handoff_notice': 'freeda_app.runtime.code_backend_journal', 'handoff_text': 'freeda_app.runtime.code_backend_journal', 'is_oversized': 'freeda_app.runtime.code_backend_sessions', 'link_session': 'freeda_app.runtime.code_backend_sessions', 'mark_backend': 'freeda_app.runtime.code_backend_sessions', 'mark_oversized': 'freeda_app.runtime.code_backend_sessions', 'may_continue_latest': 'freeda_app.runtime.code_backend_sessions', 'native_session_bytes': 'freeda_app.runtime.code_backend_sessions', 'native_turns': 'freeda_app.runtime.code_backend_sessions', 'needs_handoff': 'freeda_app.runtime.code_backend_sessions', 'prune_turns': 'freeda_app.runtime.code_backend_journal', 'read_turns': 'freeda_app.runtime.code_backend_journal', 'register_session': 'freeda_app.runtime.code_backend_sessions', 'session_for': 'freeda_app.runtime.code_backend_sessions', 'session_ids_for': 'freeda_app.runtime.code_backend_sessions', 'set_backend_session': 'freeda_app.runtime.code_backend_sessions', 'set_prompt_details': 'freeda_app.runtime.code_backend_journal', 'unlink_session': 'freeda_app.runtime.code_backend_sessions', 'unpin_backend_session': 'freeda_app.runtime.code_backend_sessions', '_file_holder': 'freeda_app.runtime.code_backend_locks', '_folder_lock_path': 'freeda_app.runtime.code_backend_locks', '_key': 'freeda_app.runtime.code_backend_locks', '_try_folder_file_lock': 'freeda_app.runtime.code_backend_locks', 'hold': 'freeda_app.runtime.code_backend_locks', 'holder': 'freeda_app.runtime.code_backend_locks'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    return sys.modules[__name__]
