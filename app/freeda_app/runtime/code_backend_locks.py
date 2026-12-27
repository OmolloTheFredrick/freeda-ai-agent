"""One-writer-per-folder locking for the code backends.

Extracted from ``code_backend`` — the async folder hold and the file-lock
fallback used when two conversations share one working tree.
"""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import os
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional


def _cb():
    import sys
    return sys.modules.get("freeda_app.runtime.code_backend") or __import__("freeda_app.runtime.code_backend", fromlist=["x"])


# ---------------------------------------------------------------------------
# One writer per folder
# ---------------------------------------------------------------------------
_folder_locks: dict[str, threading.Lock] = {}
_holders: dict[str, str] = {}


def _key(path: str) -> str:
    return os.path.realpath(path or os.getcwd())


def holder(path: str) -> str:
    """Which backend is working in ``path`` right now ("" if none)."""
    with _cb()._lock:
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
    with _cb()._lock:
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
    with _cb()._lock:
        _holders[key] = owner
    try:
        yield
    finally:
        with _cb()._lock:
            _holders.pop(key, None)
        if shared is not None:
            try:
                fcntl.flock(shared, fcntl.LOCK_UN)
                shared.close()
            except OSError:
                pass
        lock.release()


def _folder_lock_path(key: str) -> Path:
    return _cb().LOCK_DIR / f"folder-{hashlib.sha1(key.encode()).hexdigest()[:16]}.lock"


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

