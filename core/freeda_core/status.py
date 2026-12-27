"""A small, owner-set shared status line ("what is Fred doing?").

Long-term memory is per principal and working memory is per principal + session,
so a partner or family member asking "what's Fred doing?" cannot see the owner's
own remarks. A *status* is deliberately the exception: one short line the owner
sets himself ("going to bed", "at work until 6", "flying, offline") that readers
in allowed roles may see.

Privacy and lifecycle:

  * only the owner may set or clear it;
  * it is visible only to the roles in ``visible_to`` (default partner + family);
  * it expires after ``ttl_minutes`` (default 12 hours), so a stale "going to
    bed" does not linger; ``ttl_minutes=0`` means no expiry;
  * the text is redacted on write with the same rule as memory.

It is stored as one 0600 JSON file at ``<home>/global/status.json`` — global on
purpose, because a status crosses principals by design.

Standard library only.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional

from . import paths, redact

DEFAULT_TTL_MINUTES = 720
DEFAULT_VISIBLE_TO = ("partner", "family")
#: A status is a line, not a paragraph.
MAX_CHARS = 280


def status_path() -> Path:
    """The shared status file; overridable so tests never write the real one."""
    override = os.environ.get("FREEDA_STATUS_PATH")
    if override:
        return Path(override).expanduser()
    return paths.home() / "global" / "status.json"


def _read() -> dict[str, Any]:
    try:
        data = json.loads(status_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _clean(text: Any) -> str:
    """One safe line: redacted, whitespace-collapsed, length-capped."""
    try:
        safe, _counts = redact.redact(str(text or ""))
    except Exception:  # noqa: BLE001 - never fail a write over redaction
        safe = str(text or "")
    return " ".join(safe.split())[:MAX_CHARS].strip()


def _role_of(principal: Any) -> str:
    """The role of a ``Principal`` (or ``None``/a plain role string)."""
    if principal is None:
        return "owner"
    role = getattr(principal, "role", None)
    if role:
        return str(role)
    text = str(principal).strip()
    return text or "owner"


def _expired(item: dict[str, Any], now: float) -> bool:
    expires = int(item.get("expires") or 0)
    return bool(expires) and now >= float(expires)


def set_status(principal: Any, text: str, *,
               ttl_minutes: int = DEFAULT_TTL_MINUTES,
               visible_to: Optional[Any] = None,
               now: Optional[float] = None) -> dict[str, Any]:
    """Set the owner's shared status, or clear it when ``text`` is empty.

    Raises :class:`PermissionError` for a non-owner principal. Returns the
    stored item (or ``{}`` after a clear).
    """
    role = _role_of(principal)
    if role and role != "owner":
        raise PermissionError("only the owner may set the shared status")
    cleaned = _clean(text)
    if not cleaned:
        clear_status(principal)
        return {}
    now_ts = float(now if now is not None else time.time())
    ttl = int(ttl_minutes if ttl_minutes is not None else DEFAULT_TTL_MINUTES)
    expires = int(now_ts + ttl * 60) if ttl > 0 else 0
    allowed = tuple(str(r).strip() for r in (visible_to or DEFAULT_VISIBLE_TO)
                    if str(r).strip())
    item = {
        "text": cleaned,
        "updated": int(now_ts),
        "expires": expires,
        "by": "owner",
        "visible_to": list(allowed or DEFAULT_VISIBLE_TO),
    }
    paths.write_private(status_path(), json.dumps(item, indent=2) + "\n")
    return item


def clear_status(principal: Any = None) -> bool:
    """Remove the shared status. Only the owner may do this."""
    role = _role_of(principal)
    if role and role != "owner":
        raise PermissionError("only the owner may clear the shared status")
    try:
        status_path().unlink()
    except FileNotFoundError:
        return False
    except OSError:
        return False
    return True


def current(*, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """The stored status, or ``None`` when unset, empty or expired."""
    item = _read()
    if not str(item.get("text") or "").strip():
        return None
    now_ts = float(now if now is not None else time.time())
    if _expired(item, now_ts):
        return None
    return item


def for_role(role: str, *, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """The status, if ``role`` may see it; otherwise ``None`` (fail closed)."""
    item = current(now=now)
    if item is None:
        return None
    role = str(role or "").strip()
    if role == "owner":
        return item
    allowed = {str(r).strip() for r in (item.get("visible_to") or ())}
    return item if role in allowed else None


def age_text(item: Optional[dict[str, Any]], *, now: Optional[float] = None) -> str:
    """A short "12 min ago"-style age for a status, or ``""``."""
    updated = int((item or {}).get("updated") or 0)
    if not updated:
        return ""
    now_ts = float(now if now is not None else time.time())
    secs = max(0, int(now_ts - updated))
    if secs < 60:
        return "just now"
    minutes = secs // 60
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    return f"{hours // 24}d ago"


def block_for_role(role: str, *, now: Optional[float] = None) -> str:
    """The prompt block for a role that may see the status, or ``""``."""
    item = for_role(role, now=now)
    if item is None:
        return ""
    age = age_text(item, now=now)
    when = f" (set {age})" if age else ""
    return (
        "\n## Fred's status (shared by him, authoritative)\n"
        f"Fred set this himself: \"{item['text']}\"{when}. "
        "Use it only to answer what he is doing; do not turn it into a task.\n"
    )


def summary(role: str, *, now: Optional[float] = None) -> str:
    """One-line tool output for ``status_get``."""
    item = for_role(role, now=now)
    if item is None:
        return "no status is set"
    age = age_text(item, now=now)
    suffix = f" (set {age})" if age else ""
    return f"Fred's status: {item['text']}{suffix}"