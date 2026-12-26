"""Session management for the local-qwen client.

Extracted methods of ``LocalLMClient`` — same delegate contract as the other
leaves."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _isolated_principal(self) -> Any:
    """The resolved non-owner principal this turn is isolated for, or None."""
    p = getattr(self, "_turn_principal", None)
    if p is None:
        return None
    if _facade()._principal_session_key("x", p) == "x":
        return None
    return p


def _get_session(self, provider: str) -> Any:
    fa = _facade()._agent()
    key = _facade()._principal_session_key(provider, getattr(self, "_turn_principal", None))
    if key != provider:
        # A resolved non-owner principal gets its own transcript, so one
        # person's history never becomes another's context. The desktop's
        # shared chat is neither followed nor continued for this turn.
        with self._session_lock:
            if key not in self._sessions:
                path = fa.SESSION_DIR / f"freeda-{key}.jsonl"
                session = fa.SessionManager.open(path)
                if not path.exists() or path.stat().st_size == 0:
                    session.write_header()
                self._sessions[key] = session
            return self._sessions[key]
    with self._session_lock:
        if self._resumed is not None and self._resumed.exists():
            if "__resumed__" not in self._sessions:
                self._sessions["__resumed__"] = fa.SessionManager.open(self._resumed)
            return self._sessions["__resumed__"]
        provider = self._live_key or provider
        self._live_key = provider
        if provider not in self._sessions:
            if provider == "lmstudio":
                self._sessions[provider] = fa.get_session(persist=True)
            else:
                path = fa.SESSION_DIR / f"freeda-{provider}.jsonl"
                session = fa.SessionManager.open(path)
                if not path.exists() or path.stat().st_size == 0:
                    session.write_header()
                self._sessions[provider] = session
        return self._sessions[provider]


def active_session_path(self) -> str:
    """The transcript new turns are appended to, if any."""
    with self._session_lock:
        live = self._live_key
        resumed = self._resumed
    try:
        fa = _facade()._agent()
        prov = self._active_provider()
        if self._is_opencode(prov):
            return str(resumed) if resumed is not None else ""
        name = live or prov.name
        key = _facade()._principal_session_key(
            name, getattr(self, "_turn_principal", None))
        if key != name:
            # An isolated principal's own transcript takes precedence over
            # any desktop-followed or resumed file.
            return str(Path(fa.SESSION_DIR) / f"freeda-{key}.jsonl")
        if resumed is not None:
            return str(resumed)
        if name == "lmstudio":
            return str(Path(fa.SESSION_DIR) / "freeda.jsonl")
        return str(Path(fa.SESSION_DIR) / f"freeda-{name}.jsonl")
    except Exception:
        return str(resumed) if resumed is not None else ""


def resume_session(self, path: Any) -> str:
    """Continue an existing transcript instead of the live provider file.

    The chosen file is *not* moved: subsequent turns append to it in place,
    which keeps the sidebar row and the on-disk history in sync.  The pin is
    dropped by :meth:`reset_session` (or by resuming another transcript).
    """
    fa = _facade()._agent()
    target = Path(path)
    if target.parent != Path(fa.SESSION_DIR):
        target = Path(fa.SESSION_DIR) / target.name
    if not target.exists():
        raise _facade().APIError(f"session file not found: {target}")
    session = fa.SessionManager.open(target)
    dropped = _facade()._trim_transcript(session, _facade().RESUME_TOKEN_BUDGET)
    with self._session_lock:
        self._resumed = target
        self._sessions["__resumed__"] = session
    self._mark_shared_seen()
    self.publish_shared_chat()
    return {"path": str(target), "dropped": dropped, "kept": len(session.messages)}


def _active_size(self) -> tuple[str, int]:
    path = self.active_session_path()
    try:
        return path, (Path(path).stat().st_size if path else -1)
    except OSError:
        return path, -1


def _mark_shared_seen(self) -> None:
    self._shared_seen = self._active_size()


def publish_shared_chat(self) -> None:
    """Record the active transcript so the other device continues it."""
    if self.share_role != "lead":
        return
    path = self.active_session_path()
    if not path:
        return
    with self._session_lock:
        resumed = self._resumed is not None
    try:
        _facade().SHARED_CHAT.parent.mkdir(parents=True, exist_ok=True)
        tmp = _facade().SHARED_CHAT.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"path": path, "resumed": resumed,
                                   "updated": time.time()}), encoding="utf-8")
        tmp.replace(_facade().SHARED_CHAT)
    except OSError:
        pass


def sync_shared_chat(self) -> None:
    """Before a turn: follow the lead's transcript and reload outside appends."""
    if self.share_role == "follow" and self.follow_lead:
        try:
            data = json.loads(_facade().SHARED_CHAT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        path = str((data or {}).get("path") or "")
        if path and Path(path).is_file():
            target = Path(path)
            if data.get("resumed"):
                if self._resumed != target:
                    self.resume_session(target)
            else:
                name = target.name
                key = ("lmstudio" if name == "freeda.jsonl"
                       else name[len("freeda-"):-len(".jsonl")]
                       if name.startswith("freeda-") and name.endswith(".jsonl") else "")
                if key:
                    with self._session_lock:
                        self._resumed = None
                        self._sessions.pop("__resumed__", None)
                        self._live_key = key
    path, size = self._active_size()
    seen = self._shared_seen
    if seen is None or seen == (path, size):
        return
    # The other device appended to this transcript: reload it from disk.
    with self._session_lock:
        resumed = self._resumed
        if resumed is None:
            self._sessions.pop(self._live_key or "", None)
            if Path(path).name == "freeda.jsonl":
                self._sessions.pop("lmstudio", None)
    if resumed is not None:
        self.resume_session(resumed)
    self._shared_seen = (path, size)


def unpin_resumed(self) -> None:
    """Stop continuing a resumed Freeda transcript (history stays on disk).

    Used when the user opens a code session from the project browser: the
    next turn belongs to that session's conversation, not the old pin.
    """
    with self._session_lock:
        self._resumed = None
        self._sessions.pop("__resumed__", None)
    self.publish_shared_chat()


def has_resumed_session(self) -> bool:
    """Whether turns append to a restored transcript rather than the live one.

    A mode guard asks this before a switch: while a chat session is resumed,
    a turn continues that session, so the owner is asked to confirm.
    """
    with self._session_lock:
        return self._resumed is not None


def forget_session_file(self, path: Any) -> bool:
    """Clear a resumed-session pin when its transcript is being deleted.

    Returns True when the file is currently pinned as the resumed session;
    callers can then safely clear that pin before unlinking the transcript.
    """
    target = Path(path)
    try:
        target = target.resolve()
    except OSError:
        target = target.absolute()
    with self._session_lock:
        resumed = False
        if self._resumed is not None:
            try:
                resumed = self._resumed.resolve() == target
            except OSError:
                resumed = self._resumed.absolute() == target
            if resumed:
                self._resumed = None
                self._sessions.pop("__resumed__", None)
        return resumed


def discard_session_cache(self, path: Any) -> None:
    """Drop a cached provider session for a non-active transcript file."""
    target = Path(path)
    try:
        target = target.resolve()
    except OSError:
        target = target.absolute()
    fa = _facade()._agent()
    with self._session_lock:
        if target.parent != Path(fa.SESSION_DIR).resolve():
            return
        name = target.name
        provider = None
        if name == "freeda.jsonl":
            provider = "lmstudio"
        elif name.startswith("freeda-") and name.endswith(".jsonl"):
            provider = name[len("freeda-"):-len(".jsonl")]
        if provider:
            self._sessions.pop(provider, None)
            if self._live_key == provider:
                self._live_key = None


def reset_session(self, provider: Optional[str] = None) -> list[str]:
    """Start a fresh conversation for one provider (or all of them).

    Drops the cached ``SessionManager`` objects and rotates the on-disk
    ``freeda-*.jsonl`` history aside, so the next turn opens an empty
    session without destroying the previous transcript.  Also clears any
    transcript selected with :meth:`resume_session`.
    """
    fa = _facade()._agent()
    if provider is None:
        try:
            from freeda_app.runtime import code_backend
            code_backend.new_conversation()
        except Exception:
            pass
    with self._session_lock:
        self._resumed = None
        self._sessions.pop("__resumed__", None)
        if provider is None or self._live_key == provider:
            self._live_key = None
        for name in list(self._sessions):
            if provider is None or name == provider:
                self._sessions.pop(name, None)
    rotated: list[str] = []
    stamp = int(time.time())
    try:
        for path in Path(fa.SESSION_DIR).glob("freeda-*.jsonl"):
            if provider and path.name != f"freeda-{provider}.jsonl":
                continue
            dest = path.with_name(f"{path.name}.{stamp}.bak")
            path.replace(dest)
            rotated.append(str(dest))
    except OSError:
        pass
    self.publish_shared_chat()
    return rotated

