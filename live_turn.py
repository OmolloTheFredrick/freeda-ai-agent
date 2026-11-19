"""Small cross-process snapshot of Freeda's latest live chat turn.

The desktop and mobile bridge have separate model clients. This file lets any
connected surface recover the active prompt and its streamed progress after a
socket or window reconnects.
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional


_BUFFER_LOCK = threading.RLock()
_PENDING: dict[str, dict[str, Any]] = {}
_FLUSH_INTERVAL = 0.35


def _path() -> Path:
    return Path(os.environ.get("FREEDA_LIVE_TURN_FILE") or
                (Path.home() / ".freeda" / "live_turn.json"))


def _locked(path: Path):
    class Lock:
        def __enter__(self):
            path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = path.with_suffix(path.suffix + ".lock").open("a+")
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
            return self

        def __exit__(self, *_exc):
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
    return Lock()


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict[str, Any]) -> None:
    fd, name = tempfile.mkstemp(prefix=".live-turn-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def begin(prompt: str, source: str, mode: str = "chat") -> Optional[str]:
    """Start a new shared live turn and return its identifier."""
    path = _path()
    turn_id = uuid.uuid4().hex
    now = time.time()
    data = {
        "id": turn_id, "source": str(source or "desktop"),
        "origin": str(source or "desktop"), "owner": str(source or "desktop"),
        "mode": str(mode or "chat"), "prompt": str(prompt or "")[:100_000],
        "status": "active", "started_at": now, "updated_at": now,
        "text": "", "reasoning": "", "events": [],
    }
    try:
        with _BUFFER_LOCK:
            _PENDING.clear()
        with _locked(path):
            _write(path, data)
        return turn_id
    except OSError:
        return None


def event(turn_id: Optional[str], name: str, payload: Optional[dict] = None) -> None:
    """Append one progress event if this turn is still the current snapshot."""
    if not turn_id:
        return
    path = _path()
    try:
        info = payload if isinstance(payload, dict) else {}
        safe = json.loads(json.dumps(info, ensure_ascii=False, default=str))
        now = time.time()
        with _BUFFER_LOCK:
            pending = _PENDING.setdefault(turn_id, {"text": "", "reasoning": "", "events": [], "last_flush": 0.0})
            if name in {"text", "reasoning"}:
                pending[name] = (pending[name] + str(info.get("text") or ""))[-(100_000 if name == "text" else 40_000):]
                if now - pending["last_flush"] < _FLUSH_INTERVAL:
                    return
            else:
                pending["events"].append({"type": str(name), "data": safe, "at": now})
            pending["last_flush"] = now
            flush = {key: pending[key] for key in ("text", "reasoning", "events")}
            pending.update(text="", reasoning="", events=[])
            with _locked(path):
                data = _read(path)
                if data.get("id") != turn_id or data.get("status") != "active":
                    return
                data["text"] = (data.get("text", "") + flush["text"])[-100_000:]
                data["reasoning"] = (data.get("reasoning", "") + flush["reasoning"])[-40_000:]
                data.setdefault("events", []).extend(flush["events"])
                data["events"] = data["events"][-500:]
                data["updated_at"] = now
                _write(path, data)
    except OSError:
        return


def finish(turn_id: Optional[str], status: str = "complete", reply: str = "",
           error: str = "") -> None:
    """Mark a turn complete while retaining its final streamed context."""
    if not turn_id:
        return
    path = _path()
    try:
        with _BUFFER_LOCK:
            pending = _PENDING.pop(turn_id, None)
        with _locked(path):
            data = _read(path)
            if data.get("id") != turn_id:
                return
            if pending:
                data["text"] = (data.get("text", "") + pending["text"])[-100_000:]
                data["reasoning"] = (data.get("reasoning", "") + pending["reasoning"])[-40_000:]
                data.setdefault("events", []).extend(pending["events"])
                data["events"] = data["events"][-500:]
            data["status"] = status if status in {"complete", "error", "stopped"} else "complete"
            if reply:
                data["reply"] = str(reply)[-100_000:]
                if not data.get("text"):
                    data["text"] = data["reply"]
            if error:
                data["error"] = str(error)[:4000]
            data["finished_at"] = time.time()
            data["updated_at"] = data["finished_at"]
            _write(path, data)
    except OSError:
        return


def snapshot() -> dict[str, Any]:
    """Return the latest turn snapshot, or an empty idle record."""
    path = _path()
    try:
        with _locked(path):
            data = _read(path)
        if not data:
            return {"status": "idle", "events": []}
        return data
    except OSError:
        return {"status": "idle", "events": []}


def owner() -> str:
    """The face that currently drives the latest turn, or "" when idle."""
    data = snapshot()
    if not data.get("id"):
        return ""
    return str(data.get("owner") or data.get("source") or "")


def claim(turn_id: str, surface: str) -> Optional[dict[str, Any]]:
    """Give ``surface`` ownership of an active turn (the "Work from here" button).

    The origin device keeps streaming; ownership only decides where approval
    cards are shown. Returns the updated snapshot, or None when the turn is
    gone, finished, or ``surface`` is empty.
    """
    surface = str(surface or "").strip()
    if not turn_id or not surface:
        return None
    path = _path()
    try:
        with _locked(path):
            data = _read(path)
            if data.get("id") != turn_id or data.get("status") != "active":
                return None
            data["owner"] = surface
            data["taken_over_at"] = time.time()
            data["updated_at"] = data["taken_over_at"]
            _write(path, data)
            return data
    except OSError:
        return None
