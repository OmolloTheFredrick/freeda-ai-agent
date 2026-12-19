"""Read-only Outlook inbox: the newest inbox messages, as plain rows.

The Home inbox widget shows the owner's Gmail; this layers the **Outlook**
inbox beside it (scope §12 of ``docs/HOME_INBOX_WIDGET_PLAN.md``) when both
``FREEDA_HOME_INBOX`` and ``FREEDA_OFFICE_365`` are on. It reuses the one MCP
session in :mod:`m365_session` (via ``o365_list_mail``) and never sends or
changes anything. Metadata only — sender, subject, preview, age — never bodies.
Never raises: a failure returns ``([], "<reason>")``.

Rows normalise to the same shape ``gmail_inbox`` uses, plus a ``read`` flag, a
``source`` tag and a ``url``:

    {id, sender, subject, snippet, ts, read, source: "outlook", url}
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Callable, List, Optional

from freeda_app.integrations import m365_session

#: Which inbox the profile reads.
FOLDER = "inbox"
#: A widget never needs a long list; keep the read bounded.
MAX_LIMIT = 25
#: Read a wider window than we show, then filter to unread and cap — so read
#: mail in the newest slice does not hide older unread mail.
_SEARCH_WINDOW = 25


def enabled() -> bool:
    """True when the Home inbox should also show Outlook (both flags on)."""
    try:
        from freeda_app.integrations import gmail_inbox

        return gmail_inbox.enabled() and m365_session.enabled()
    except Exception:  # noqa: BLE001 - a missing flag module is simply "off"
        return False


def available() -> bool:
    """True when the Office 365 account is ready to read. Never raises."""
    try:
        return not m365_session.gate()
    except Exception:  # noqa: BLE001 - an unimportable session is unavailable
        return False


def setup_hint() -> str:
    """A short, actionable reason Outlook cannot be read yet. Never raises."""
    try:
        return m365_session.setup_hint()
    except Exception as exc:  # noqa: BLE001 - a missing session must not break Home
        return f"Outlook is unavailable: {type(exc).__name__}"


def _epoch(value: Any) -> float:
    """A ``local_timestamp`` ('2026-12-11 01:12:45', local time) as an epoch."""
    text = str(value or "").strip()
    if not text:
        return 0.0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    return 0.0


def fetch(limit: int = 5, *, session: Optional[Callable[[str, dict], str]] = None
          ) -> tuple[List[dict[str, Any]], str]:
    """The newest unread Outlook inbox rows, plus an error string. Never raises.

    ``session`` is an injectable ``call_text(tool, args)`` for tests; it defaults
    to :func:`m365_session.call_text`.
    """
    try:
        want = max(1, min(int(limit or 5), MAX_LIMIT))
    except (TypeError, ValueError):
        want = 5
    call = session or m365_session.call_text
    try:
        raw = call("o365_list_mail", {"folder": FOLDER, "limit": max(want * 5, _SEARCH_WINDOW)})
    except Exception as exc:  # noqa: BLE001 - a read must never break Home
        return [], f"{type(exc).__name__}: {exc}"
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return [], ""
    elements = data.get("elements") if isinstance(data, dict) else None
    if not isinstance(elements, list):
        return [], ""
    rows: List[dict[str, Any]] = []
    for event in elements:
        if not isinstance(event, dict):
            continue
        rows.append({
            "id": str(event.get("email_id") or ""),
            "sender": str(event.get("from_name") or event.get("from_email") or ""),
            "subject": str(event.get("subject") or "(no subject)"),
            "snippet": str(event.get("body_preview") or ""),
            "ts": _epoch(event.get("local_timestamp")),
            "read": bool(event.get("is_read")),
            "source": "outlook",
            "url": str(event.get("outlook_url") or event.get("web_link") or ""),
        })
    rows.sort(key=lambda row: row["ts"], reverse=True)
    return rows[:want], ""
