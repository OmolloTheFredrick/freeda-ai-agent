"""Owner reminders shown on the workspace Home view.

A small, owner-managed list: the ``reminders`` tool adds, edits and deletes
items, and the Home view's Reminders widget reads them. Each reminder has a due
time (epoch seconds) and a done flag.

Stored as one 0600 JSON list at
``<home>/principals/owner/reminders.json``. Standard library only.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from . import paths, redact

MAX_ITEMS = 200
MAX_TEXT = 280
DEFAULT_SNOOZE_MINUTES = 60
#: The shortest calendar block a reminder may occupy (the Home agenda floors here).
MIN_BLOCK_MINUTES = 15
_TRUE = {"1", "true", "yes", "on"}


def loop_enabled() -> bool:
    """The due-reminder loop is off unless ``FREEDA_REMINDERS_LOOP`` is a true word."""
    return str(os.environ.get("FREEDA_REMINDERS_LOOP") or "").strip().lower() in _TRUE


def _block_minutes(value: Any) -> int:
    """A reminder's calendar-block minutes, floored at :data:`MIN_BLOCK_MINUTES`."""
    try:
        return max(MIN_BLOCK_MINUTES, int(value))
    except (TypeError, ValueError):
        return MIN_BLOCK_MINUTES


def reminders_path() -> Path:
    """The owner's reminders file; overridable so tests never write the real one."""
    override = os.environ.get("FREEDA_REMINDERS_PATH")
    if override:
        return Path(override).expanduser()
    return paths.principal_root("owner") / "reminders.json"


def _read() -> list[dict[str, Any]]:
    try:
        data = json.loads(reminders_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _write(items: list[dict[str, Any]]) -> None:
    paths.write_private(reminders_path(), json.dumps(items, indent=2) + "\n")


def _clean(text: Any, limit: int) -> str:
    try:
        safe, _counts = redact.redact(str(text or ""))
    except Exception:  # noqa: BLE001 - never fail a write over redaction
        safe = str(text or "")
    return " ".join(safe.split())[:limit].strip()


def _role_of(principal: Any) -> str:
    if principal is None:
        return "owner"
    role = getattr(principal, "role", None)
    if role:
        return str(role)
    return str(principal).strip() or "owner"


def _owner_only(principal: Any) -> None:
    role = _role_of(principal)
    if role and role != "owner":
        raise PermissionError("only the owner may manage reminders")


def _epoch(value: Any) -> int:
    """Coerce a due time to epoch seconds; refuse what cannot be read."""
    if value is None or value == "":
        raise ValueError("a reminder needs a due time")
    try:
        return int(float(value))
    except (TypeError, ValueError):
        raise ValueError(f"could not read a due time from {value!r}") from None


def _find(items: list[dict[str, Any]], rid: Any) -> int:
    target = str(rid or "").strip()
    for index, item in enumerate(items):
        if str(item.get("id")) == target:
            return index
    return -1


def add(principal: Any, text: str, due: Any, *, source: str = "",
        duration_minutes: Any = None,
        now: Optional[float] = None) -> dict[str, Any]:
    """Add one reminder. Owner only; empty text or an unreadable due is refused."""
    _owner_only(principal)
    clean = _clean(text, MAX_TEXT)
    if not clean:
        raise ValueError("a reminder needs some text")
    now_ts = int(now if now is not None else time.time())
    item = {
        "id": "r_" + uuid.uuid4().hex[:10],
        "text": clean,
        "due": _epoch(due),
        "done": False,
        "source": _clean(source, 60),
        "duration_minutes": _block_minutes(duration_minutes),
        "created": now_ts,
        "updated": now_ts,
    }
    items = _read()
    items.append(item)
    _write(items[-MAX_ITEMS:])
    return item


def edit(principal: Any, rid: str, *, text: Optional[str] = None,
         due: Any = None, done: Optional[bool] = None,
         duration_minutes: Any = None,
         now: Optional[float] = None) -> dict[str, Any]:
    """Change a reminder. A field left as ``None`` is unchanged."""
    _owner_only(principal)
    items = _read()
    index = _find(items, rid)
    if index < 0:
        raise KeyError(f"no reminder {rid!r}")
    item = items[index]
    if text is not None:
        clean = _clean(text, MAX_TEXT)
        if not clean:
            raise ValueError("a reminder needs some text")
        item["text"] = clean
    if due is not None:
        item["due"] = _epoch(due)
        item.pop("notified_at", None)  # a new due time fires again
    if done is not None:
        item["done"] = bool(done)
    if duration_minutes is not None:
        item["duration_minutes"] = _block_minutes(duration_minutes)
    item["updated"] = int(now if now is not None else time.time())
    items[index] = item
    _write(items)
    return item


def delete(principal: Any, rid: str) -> bool:
    """Remove one reminder; ``False`` when the id is unknown."""
    _owner_only(principal)
    items = _read()
    index = _find(items, rid)
    if index < 0:
        return False
    del items[index]
    _write(items)
    return True


def set_done(principal: Any, rid: str, done: bool = True) -> bool:
    """Check a reminder off (or put it back)."""
    try:
        edit(principal, rid, done=done)
    except (KeyError, PermissionError, ValueError):
        return False
    return True


def snooze(principal: Any, rid: str, minutes: int = DEFAULT_SNOOZE_MINUTES,
           *, now: Optional[float] = None) -> dict[str, Any]:
    """Push a reminder's due time out by ``minutes`` from now."""
    _owner_only(principal)
    items = _read()
    index = _find(items, rid)
    if index < 0:
        raise KeyError(f"no reminder {rid!r}")
    now_ts = int(now if now is not None else time.time())
    item = items[index]
    item["due"] = now_ts + max(1, int(minutes)) * 60
    item["done"] = False
    item.pop("notified_at", None)  # a snoozed reminder fires again
    item["updated"] = now_ts
    items[index] = item
    _write(items)
    return item


def items(*, now: Optional[float] = None) -> list[dict[str, Any]]:
    """All reminders, soonest due first, done ones last (the Home widget's reader)."""
    rows = sorted(_read(), key=lambda item: (bool(item.get("done")), int(item.get("due") or 0)))
    return rows


def due(*, now: Optional[float] = None) -> list[dict[str, Any]]:
    """Undone reminders whose due time has passed — the scheduler's reader."""
    now_ts = float(now if now is not None else time.time())
    return [item for item in _read()
            if not item.get("done") and float(item.get("due") or 0) <= now_ts]


def due_count(*, now: Optional[float] = None) -> int:
    return len([item for item in _read() if not item.get("done")])


def fire_due(*, announce: Optional[Callable[[dict], None]] = None,
             deliver: Optional[Callable[[dict], None]] = None,
             now: Optional[float] = None) -> list[dict[str, Any]]:
    """Fire each due, un-notified reminder exactly once (the scheduler's writer).

    ``announce`` publishes the event and ``deliver`` pushes it to the surfaces;
    either may be ``None``. Delivery runs before the reminder is stamped
    ``notified_at`` (and ``updated``), so a fired reminder never fires twice;
    :func:`snooze` and a changed ``due`` clear the stamp so it fires again.
    Returns the items fired.
    """
    now_ts = float(now if now is not None else time.time())
    items = _read()
    fired: list[dict[str, Any]] = []
    for item in items:
        if item.get("done") or item.get("notified_at"):
            continue
        if float(item.get("due") or 0) > now_ts:
            continue
        if announce is not None:
            announce(item)
        if deliver is not None:
            deliver(item)
        item["notified_at"] = int(now_ts)
        item["updated"] = int(now_ts)
        fired.append(item)
    if fired:
        _write(items)
    return fired