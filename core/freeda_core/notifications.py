"""Owner notifications shown on the workspace Home view.

A small, owner-managed list: the ``notifications`` tool adds, edits and deletes
items, and the Home view's Notifications widget reads them. Unlike the shared
status line, these are the owner's own and are not shown to other roles.

Stored as one 0600 JSON list at
``<home>/principals/owner/notifications.json``. Standard library only.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from . import paths, redact

MAX_ITEMS = 100
MAX_TITLE = 120
MAX_BODY = 500
LEVELS = ("info", "success", "warning", "critical")


def notifications_path() -> Path:
    """The owner's notifications file; overridable so tests never write the real one."""
    override = os.environ.get("FREEDA_NOTIFICATIONS_PATH")
    if override:
        return Path(override).expanduser()
    return paths.principal_root("owner") / "notifications.json"


def _read() -> list[dict[str, Any]]:
    try:
        data = json.loads(notifications_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _write(items: list[dict[str, Any]]) -> None:
    paths.write_private(notifications_path(), json.dumps(items, indent=2) + "\n")


def _clean(text: Any, limit: int) -> str:
    try:
        safe, _counts = redact.redact(str(text or ""))
    except Exception:  # noqa: BLE001 - never fail a write over redaction
        safe = str(text or "")
    return " ".join(safe.split())[:limit].strip()


def _target(value: Any) -> Any:
    """A small, safe click target (``{"widget": ..., "mail_id": ...}``) or ``""``.

    The Home bell uses it to route a click to the right widget; every value is
    redacted and length-capped like the rest of the item. A target is optional, so
    an item written before targets existed stays valid ("").
    """
    if not value:
        return ""
    if isinstance(value, dict):
        out = {str(k): _clean(v, 120) for k, v in value.items()
               if isinstance(k, str) and v}
        return out or ""
    return _clean(value, 200)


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
        raise PermissionError("only the owner may manage notifications")


def _level(level: Any) -> str:
    value = str(level or "info").strip().lower()
    return value if value in LEVELS else "info"


def _find(items: list[dict[str, Any]], nid: Any) -> int:
    target = str(nid or "").strip()
    for index, item in enumerate(items):
        if str(item.get("id")) == target:
            return index
    return -1


def add(principal: Any, title: str, body: str = "", *, level: str = "info",
        source: str = "", now: Optional[float] = None,
        target: Any = None) -> dict[str, Any]:
    """Add one notification. Owner only; empty title is refused."""
    _owner_only(principal)
    clean_title = _clean(title, MAX_TITLE)
    if not clean_title:
        raise ValueError("a notification needs a title")
    now_ts = int(now if now is not None else time.time())
    item = {
        "id": "n_" + uuid.uuid4().hex[:10],
        "title": clean_title,
        "body": _clean(body, MAX_BODY),
        "level": _level(level),
        "source": _clean(source, 60),
        "target": _target(target),
        "unread": True,
        "created": now_ts,
        "updated": now_ts,
    }
    items = _read()
    items.append(item)
    _write(items[-MAX_ITEMS:])
    return item


def edit(principal: Any, nid: str, *, title: Optional[str] = None,
         body: Optional[str] = None, level: Optional[str] = None,
         unread: Optional[bool] = None,
         now: Optional[float] = None, target: Any = None) -> dict[str, Any]:
    """Change an existing notification. A field left as ``None`` is unchanged."""
    _owner_only(principal)
    items = _read()
    index = _find(items, nid)
    if index < 0:
        raise KeyError(f"no notification {nid!r}")
    item = items[index]
    if title is not None:
        clean = _clean(title, MAX_TITLE)
        if not clean:
            raise ValueError("a notification needs a title")
        item["title"] = clean
    if body is not None:
        item["body"] = _clean(body, MAX_BODY)
    if level is not None:
        item["level"] = _level(level)
    if unread is not None:
        item["unread"] = bool(unread)
    if target is not None:
        item["target"] = _target(target)
    item["updated"] = int(now if now is not None else time.time())
    items[index] = item
    _write(items)
    return item


def delete(principal: Any, nid: str) -> bool:
    """Remove one notification; ``False`` when the id is unknown."""
    _owner_only(principal)
    items = _read()
    index = _find(items, nid)
    if index < 0:
        return False
    del items[index]
    _write(items)
    return True


def mark_read(principal: Any, nid: str, *, read: bool = True) -> bool:
    """Set one notification's read flag (owner only)."""
    try:
        edit(principal, nid, unread=not read)
    except (KeyError, PermissionError, ValueError):
        return False
    return True


def mark_all_read(principal: Any, *, now: Optional[float] = None) -> int:
    """Mark every notification read; returns how many actually changed."""
    _owner_only(principal)
    items = _read()
    now_ts = int(now if now is not None else time.time())
    changed = 0
    for item in items:
        if item.get("unread"):
            item["unread"] = False
            item["updated"] = now_ts
            changed += 1
    if changed:
        _write(items)
    return changed


def clear(principal: Any) -> int:
    """Remove every notification; returns how many were removed."""
    _owner_only(principal)
    items = _read()
    if not items:
        return 0
    _write([])
    return len(items)


def items(*, unread_only: bool = False) -> list[dict[str, Any]]:
    """All notifications, newest first (the Home widget's reader)."""
    rows = sorted(_read(), key=lambda item: int(item.get("created") or 0), reverse=True)
    if unread_only:
        rows = [item for item in rows if item.get("unread")]
    return rows


def unread_count() -> int:
    return sum(1 for item in _read() if item.get("unread"))