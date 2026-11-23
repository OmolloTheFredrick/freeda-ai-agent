"""Small cross-process snapshot of Freeda's latest live chat turn.

The desktop and mobile bridge have separate model clients. This file lets any
connected surface recover the active prompt and its streamed progress after a
socket or window reconnects.

The snapshot is kept **per principal**: the owner keeps ``live_turn.json`` and a
resolved non-owner principal (today, a Telegram family/partner) gets their own
``live_turn.<id>.json``. One person's prompt can therefore never surface in
another person's window -- the desktop only ever reads the owner's file.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from freeda_core.access import principal_key


_BUFFER_LOCK = threading.RLock()
_PENDING: dict[str, dict[str, Any]] = {}
# turn id -> the file that turn belongs to, so event()/finish() land in the
# right principal's snapshot without the caller re-stating the principal.
_TURN_PATHS: dict[str, Path] = {}
_FLUSH_INTERVAL = 0.35


def _base_path() -> Path:
    return Path(os.environ.get("FREEDA_LIVE_TURN_FILE") or
                (Path.home() / ".freeda" / "live_turn.json"))


def _safe_key(key: str) -> str:
    """A filename-safe principal key (ids are config-provided, not trusted)."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(key or "")).strip("._")
    return cleaned or "principal"


def _path(principal: Any = None) -> Path:
    """The snapshot file for ``principal`` (the owner's file when unset/owner)."""
    base = _base_path()
    key = principal_key(principal)
    if key == "owner":
        return base
    return base.with_name(f"{base.stem}.{_safe_key(key)}{base.suffix}")


def _turn_path(turn_id: str) -> Path:
    with _BUFFER_LOCK:
        return _TURN_PATHS.get(turn_id) or _base_path()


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


def _merge_stream(prev: str, chunk: str) -> str:
    """Fold a streamed chunk, mirroring the phone's ``mergeLiveText``.

    OpenCode re-sends a part's whole text (cumulative), other backends send a
    delta: a chunk that already starts with what we hold replaces it, a repeat of
    the tail is ignored, anything else appends -- so nothing is doubled.
    """
    prev = str(prev or "")
    nxt = str(chunk or "")
    if not nxt:
        return prev
    if nxt.startswith(prev):
        return nxt
    if prev.endswith(nxt):
        return prev
    return prev + nxt


def _apply_ops(data: dict[str, Any], ops: list[tuple[str, Any]]) -> None:
    """Fold buffered stream events into ``data['blocks']``, in arrival order.

    The fold reads an ordered list of parts (thoughts, response streams, tool
    calls), so an in-between response is its own `Response` foldable once the
    turn lands in history or on another surface. Text/reasoning rewrite the
    trailing block of their own kind in place; every other event opens a block.
    """
    blocks = data.setdefault("blocks", [])
    for name, value in ops:
        if name == "text":
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "text":
                last["text"] = _merge_stream(str(last.get("text") or ""), value)
            else:
                blocks.append({"kind": "text", "text": str(value)})
        elif name == "reasoning":
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "reasoning":
                last["text"] = _merge_stream(str(last.get("text") or ""), value)
            else:
                blocks.append({"kind": "reasoning", "text": str(value)})
        elif name == "tool_start":
            info = value if isinstance(value, dict) else {}
            blocks.append({"kind": "tool", "name": str(info.get("name") or "tool"),
                           "args": info.get("args")})
        elif name == "tool_end":
            info = value if isinstance(value, dict) else {}
            tool = str(info.get("name") or "tool")
            result = info.get("result")
            result = "" if result is None else (
                result if isinstance(result, str)
                else json.dumps(result, ensure_ascii=False, default=str))
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "tool" and last.get("name") == tool:
                last["result"] = result[:240]
                last["error"] = info.get("error") is True
            else:
                blocks.append({"kind": "tool", "name": tool, "result": result[:240],
                               "error": info.get("error") is True})
        elif name in {"notice", "route", "brain_switch"}:
            info = value if isinstance(value, dict) else {}
            block: dict[str, Any] = {"kind": name,
                                     "name": str(info.get("label") or name)}
            if name == "notice":
                block["text"] = str(info.get("detail") or "")
            blocks.append(block)
        # state/error keep no block; they read from `events`.
    del blocks[:-200]


def begin(prompt: str, source: str, mode: str = "chat",
          principal: Any = None) -> Optional[str]:
    """Start a new live turn for ``principal`` and return its identifier."""
    path = _path(principal)
    turn_id = uuid.uuid4().hex
    now = time.time()
    data = {
        "id": turn_id, "source": str(source or "desktop"),
        "origin": str(source or "desktop"), "owner": str(source or "desktop"),
        "mode": str(mode or "chat"), "prompt": str(prompt or "")[:100_000],
        "status": "active", "started_at": now, "updated_at": now,
        "text": "", "reasoning": "", "events": [], "blocks": [],
    }
    try:
        with _BUFFER_LOCK:
            _TURN_PATHS[turn_id] = path
        with _locked(path):
            _write(path, data)
        return turn_id
    except OSError:
        with _BUFFER_LOCK:
            _TURN_PATHS.pop(turn_id, None)
        return None


def event(turn_id: Optional[str], name: str, payload: Optional[dict] = None) -> None:
    """Append one progress event if this turn is still the current snapshot."""
    if not turn_id:
        return
    path = _turn_path(turn_id)
    try:
        info = payload if isinstance(payload, dict) else {}
        safe = json.loads(json.dumps(info, ensure_ascii=False, default=str))
        now = time.time()
        with _BUFFER_LOCK:
            pending = _PENDING.setdefault(
                turn_id,
                {"text": "", "reasoning": "", "events": [], "ops": [], "last_flush": 0.0})
            if name in {"text", "reasoning"}:
                chunk = str(info.get("text") or "")
                pending[name] = (pending[name] + chunk)[-(100_000 if name == "text" else 40_000):]
                pending["ops"].append((name, chunk))
                if now - pending["last_flush"] < _FLUSH_INTERVAL:
                    return
            else:
                pending["events"].append({"type": str(name), "data": safe, "at": now})
                pending["ops"].append((str(name), safe))
            pending["last_flush"] = now
            flush = {key: pending[key] for key in ("text", "reasoning", "events", "ops")}
            pending.update(text="", reasoning="", events=[], ops=[])
            with _locked(path):
                data = _read(path)
                if data.get("id") != turn_id or data.get("status") != "active":
                    return
                data["text"] = (data.get("text", "") + flush["text"])[-100_000:]
                data["reasoning"] = (data.get("reasoning", "") + flush["reasoning"])[-40_000:]
                data.setdefault("events", []).extend(flush["events"])
                data["events"] = data["events"][-500:]
                _apply_ops(data, flush["ops"])
                data["updated_at"] = now
                _write(path, data)
    except OSError:
        return


def finish(turn_id: Optional[str], status: str = "complete", reply: str = "",
           error: str = "") -> None:
    """Mark a turn complete while retaining its final streamed context."""
    if not turn_id:
        return
    path = _turn_path(turn_id)
    try:
        with _BUFFER_LOCK:
            pending = _PENDING.pop(turn_id, None)
            _TURN_PATHS.pop(turn_id, None)
        with _locked(path):
            data = _read(path)
            if data.get("id") != turn_id:
                return
            if pending:
                data["text"] = (data.get("text", "") + pending["text"])[-100_000:]
                data["reasoning"] = (data.get("reasoning", "") + pending["reasoning"])[-40_000:]
                data.setdefault("events", []).extend(pending["events"])
                data["events"] = data["events"][-500:]
                _apply_ops(data, pending.get("ops", []))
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


def snapshot(principal: Any = None) -> dict[str, Any]:
    """Return ``principal``'s latest turn snapshot, or an empty idle record.

    With no principal this is the owner's own snapshot: a caller that has not
    named a principal (the desktop, the phone) never reads another person's turn.
    """
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
        if not data:
            return {"status": "idle", "events": []}
        return data
    except OSError:
        return {"status": "idle", "events": []}


def owner(principal: Any = None) -> str:
    """The face that currently drives the latest turn, or "" when idle."""
    data = snapshot(principal)
    if not data.get("id"):
        return ""
    return str(data.get("owner") or data.get("source") or "")


def claim(turn_id: str, surface: str,
          principal: Any = None) -> Optional[dict[str, Any]]:
    """Give ``surface`` ownership of an active turn (the "Work from here" button).

    The origin device keeps streaming; ownership only decides where approval
    cards are shown. Returns the updated snapshot, or None when the turn is
    gone, finished, or ``surface`` is empty.
    """
    surface = str(surface or "").strip()
    if not turn_id or not surface:
        return None
    path = _path(principal)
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
