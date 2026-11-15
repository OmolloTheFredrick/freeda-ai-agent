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
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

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


def _default_backend() -> str:
    value = os.environ.get("FREEDA_CODE_BACKEND", "opencode").strip().lower()
    return value if value in BACKENDS else "opencode"


def settings() -> dict[str, Any]:
    """A copy of the saved settings, with defaults filled in."""
    global _cache
    with _lock:
        if _cache is None:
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
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS)
    except OSError as exc:
        print(f"[code] could not save settings: {exc}", flush=True)


def update(**changes: Any) -> dict[str, Any]:
    global _cache
    with _lock:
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
_sessions_lock = threading.RLock()
_sessions_cache: Optional[dict[str, Any]] = None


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


def _load_sessions() -> dict[str, Any]:
    global _sessions_cache
    with _sessions_lock:
        if _sessions_cache is None:
            data: dict[str, Any] = {}
            try:
                loaded = json.loads(SESSIONS.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                pass
            _migrate_legacy(data)
            _sessions_cache = data
        return _sessions_cache


def _save_sessions(data: dict[str, Any]) -> None:
    try:
        SESSIONS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SESSIONS.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SESSIONS)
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


def session_for(conv: Any, backend: str, cwd: str = "") -> str:
    """The native session id ``backend`` last used for ``conv`` (or "")."""
    entry = _load_sessions().get(_conversation_id(conv)) or {}
    slot = (entry.get("backends") or {}).get(backend) or {}
    if cwd and slot.get("cwd") and _real(cwd) != slot["cwd"]:
        return ""            # the project folder changed: this id no longer applies
    return str(slot.get("session") or "")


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
    """Remember ``backend``'s native session id for ``conv``."""
    if not session_id:
        return
    with _sessions_lock:
        entry = _entry(conv)
        slot = entry["backends"].setdefault(backend, {})
        # Turns run in this native session, so long ones can be rotated.
        same = str(slot.get("session") or "") == str(session_id)
        slot["native_turns"] = (int(slot.get("native_turns") or 0) + 1) if same else 1
        slot["session"] = str(session_id)
        slot["updated"] = time.time()
        if cwd:
            slot["cwd"] = _real(cwd)
            entry["folder"] = entry.get("folder") or slot["cwd"]
        _save_sessions(_load_sessions())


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
                ts: Optional[float] = None, reasoning: str = "") -> int:
    """Append one message to the conversation's canonical log; return its index."""
    text = str(content or "").strip()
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
            rows.append(row)
    return rows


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
        who = "User" if row.get("role") == "user" else "Assistant"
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
            if str(slot.get("session") or "") == session_id:
                stamp = float(slot.get("updated") or 0)
                if stamp > newest:
                    best, newest = conv, stamp
    return best


def adopt(backend: str, session_id: str, folder_path: str = "") -> tuple[str, bool]:
    """Make the conversation owning ``session_id`` current: ``(conv, created)``.

    The next code turn, on either backend, then continues that session instead
    of whatever the folder last used. A session Freeda has never seen (started
    in OpenCode itself, or before the registry) gets a new conversation.
    """
    folder_path = _real(os.path.expanduser(folder_path)) if folder_path else ""
    if folder_path and not os.path.isdir(folder_path):
        folder_path = ""
    conv = conversation_for(backend, session_id)
    created = not conv
    if created:
        conv = _fresh_conversation()
        link_session(conv, backend, session_id, folder_path)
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
    nesting old history into the log.
    """
    raw = str(text or "").strip()
    if sent:
        known = sent.get(_prompt_key(raw))
        if known:
            return known
    body = raw[1:-1].strip() if len(raw) > 1 and raw[0] == raw[-1] == '"' else raw
    if not body.startswith("You are Freeda"):
        return raw
    if any(h in body for h in _HANDOFF_HEADERS):
        return ""
    paras = body.split("\n\n")
    while paras and paras[0].startswith("You are Freeda"):
        paras.pop(0)
    return "\n\n".join(paras).strip()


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
    """Conversations in ``folder_path`` that have no OpenCode session yet.

    These ran only on Copilot, so OpenCode's session list does not know them;
    the project browser lists them next to OpenCode's own sessions.
    """
    target = _real(os.path.expanduser(folder_path)) if folder_path else ""
    if not target:
        return []
    out = []
    with _sessions_lock:
        items = list(_load_sessions().items())
    for conv, entry in items:
        entry = entry or {}
        backends = entry.get("backends") or {}
        if (backends.get("opencode") or {}).get("session"):
            continue
        if not int(entry.get("turns") or 0):
            continue
        cwds = {_real(entry.get("folder") or "")} | {
            str(slot.get("cwd") or "") for slot in backends.values() if isinstance(slot, dict)}
        if target not in cwds:
            continue
        updated = max([float((slot or {}).get("updated") or 0) for slot in backends.values()]
                      + [float(entry.get("created") or 0)])
        out.append({"conversation": conv, "updated": updated,
                    "backends": sorted(b for b, slot in backends.items()
                                       if isinstance(slot, dict) and slot.get("session")),
                    "turns": int(entry.get("turns") or 0)})
    out.sort(key=lambda row: row["updated"], reverse=True)
    return out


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
    while not lock.acquire(blocking=False):
        if not told and on_wait is not None:
            told = True
            try:
                on_wait(holder(key) or "another agent")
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
        lock.release()
