"""Code-mode backend choice (OpenCode or GitHub Copilot) and the folder lock.

Freeda's code mode can drive either OpenCode (``agent.stream_opencode``) or
GitHub Copilot (:mod:`copilot_agent`). Both edit the project folder selected in
the workspace, so this module also owns one lock per folder: a turn that may
change files holds it, and a second agent asked to work in the same folder
waits instead of editing alongside the first.

Settings live in ``~/.freeda/code_backend.json``::

    {"backend": "opencode" | "copilot", "folder": "/abs/path",
     "copilot_model": "", "conversation": "c-..."}

``FREEDA_CODE_BACKEND`` sets the default backend when nothing is saved.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

BACKENDS = ("opencode", "copilot")
SETTINGS = Path.home() / ".freeda" / "code_backend.json"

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
            if not data.get("conversation"):
                data["conversation"] = _new_token()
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
    return update(folder=path)["folder"]


def workdir() -> str:
    """Where a code-mode turn runs: the selected folder, else Freeda's cwd."""
    return folder() or os.getcwd()


def conversation() -> str:
    """The id of the Freeda conversation that code turns belong to."""
    return str(settings()["conversation"])


def new_conversation() -> str:
    """Start a new Freeda conversation (the "New session" button)."""
    return str(update(conversation=_new_token())["conversation"])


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
