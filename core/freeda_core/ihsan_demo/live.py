"""A live-inbox adapter for the Ihsan demo: the owner's real Gmail + Outlook.

The demo's default tenant is the mock (``fixtures.py``) so tests never touch the
network. With ``FREEDA_IHSAN_DEMO_LIVE`` on, :class:`LiveInbox` replaces the mock
inbox with rows read from the same read layers the ``email`` tool uses
(``gmail_inbox`` and ``outlook_inbox``), merged and mapped to the tenant's row
shape ``{id, from, subject, received, body}`` so the workflows do not change.

Reads only. It never sends, labels, archives or changes mail: the demo's own
authority gate and DLP still apply on top, and any write path (``send_draft``)
still needs the Level 2 card. A read failure is an empty list plus a reason in
``last_errors``, never an exception.

Ids are namespaced (``gmail:<id>`` / ``outlook:<id>``) so the two accounts cannot
collide and a held draft keeps a stable id across the run. The list read uses each
account's preview/snippet as ``body``; :meth:`LiveInbox.message` fetches the full
body for the one email the presenter opens.
"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime
from typing import Any, Callable, Optional

from .m365 import MockM365

ENV_FLAG = "FREEDA_IHSAN_DEMO_LIVE"
_TRUE = {"1", "true", "yes", "on"}
DEFAULT_LIMIT = 5
MAX_LIMIT = 25

#: A lister returns ``(rows, error)``; a reader returns the full plain-text body.
Lister = Callable[[int], "tuple[list[dict[str, Any]], str]"]
Reader = Callable[[str], str]


def enabled() -> bool:
    """True when the demo should read the live inbox (``FREEDA_IHSAN_DEMO_LIVE``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def _iso(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).astimezone().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _decode(data: Any) -> str:
    if not data:
        return ""
    try:
        raw = base64.urlsafe_b64decode(str(data) + "=" * (-len(str(data)) % 4))
    except (ValueError, base64.binascii.Error):
        return ""
    return raw.decode("utf-8", errors="replace")


def _extract_text(payload: dict[str, Any]) -> str:
    """Best-effort plain text for a Gmail ``payload`` (plain preferred, else HTML)."""
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType") or "")
        data = (part.get("body") or {}).get("data")
        if mime == "text/plain" and data:
            plain.append(_decode(data))
        elif mime == "text/html" and data:
            html.append(_decode(data))
        for child in part.get("parts") or []:
            walk(child)

    walk(payload)
    if plain:
        return "\n".join(plain).strip()
    if html:
        text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html[0])
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        return re.sub(r"\s{2,}", " ", text).strip()
    return ""


# --------------------------------------------------------------- real readers
def _default_gmail_list(limit: int) -> tuple[list[dict[str, Any]], str]:
    import gmail_inbox

    # Every recent inbox message, read or unread (the demo shows the inbox, not
    # only the unread slice the Home widget uses).
    return gmail_inbox.fetch(limit=limit, query="in:inbox")


def _default_outlook_list(limit: int) -> tuple[list[dict[str, Any]], str]:
    import outlook_inbox

    return outlook_inbox.fetch(limit=limit)


def _gmail_read(mid: str) -> str:
    import gmail_client
    import gmail_inbox

    # Reuse the Home inbox's process-wide lock: gmail_client keeps one long-lived
    # httplib2 connection that is not thread-safe, and a concurrent read trips an
    # SSL "record layer failure".
    with gmail_inbox._FETCH_LOCK:  # noqa: SLF001 - one connection, one lock
        message = gmail_client.build_service().users().messages().get(
            userId="me", id=mid, format="full").execute()
    return _extract_text(message.get("payload") or {}) or str(message.get("snippet") or "")


def _outlook_read(mid: str) -> str:
    import m365_session

    raw = m365_session.call_text("o365_get_mail", {"email_id": mid, "body_format": "text"})
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return str(raw or "").strip()
    if isinstance(data, dict):
        for key in ("body_text", "body", "content", "bodyPreview", "body_preview"):
            if data.get(key):
                return str(data[key]).strip()
        elements = data.get("elements")
        if isinstance(elements, list) and elements and isinstance(elements[0], dict):
            for key in ("body_text", "body", "bodyPreview", "body_preview"):
                if elements[0].get(key):
                    return str(elements[0][key]).strip()
    return ""


class LiveInbox(MockM365):
    """The mock tenant with the inbox read live from Gmail + Outlook.

    Calendar, deal, deadlines, commitments, voice note, drafts and sent mail stay
    the mock (``fixtures.py``); only ``messages``/``message`` are live.
    """

    def __init__(self, *, root: Optional[Any] = None, limit: int = DEFAULT_LIMIT,
                 gmail_list: Optional[Lister] = None,
                 outlook_list: Optional[Lister] = None,
                 gmail_read: Optional[Reader] = None,
                 outlook_read: Optional[Reader] = None) -> None:
        super().__init__(root)
        try:
            self.limit = max(1, min(int(limit), MAX_LIMIT))
        except (TypeError, ValueError):
            self.limit = DEFAULT_LIMIT
        self._gmail_list = gmail_list or _default_gmail_list
        self._outlook_list = outlook_list or _default_outlook_list
        self._gmail_read = gmail_read or _gmail_read
        self._outlook_read = outlook_read or _outlook_read
        self._cache: list[dict[str, Any]] = []
        #: source -> why its last read failed (empty when it succeeded).
        self.last_errors: dict[str, str] = {}

    # -- the live inbox ----------------------------------------------------
    def messages(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for source, lister in (("gmail", self._gmail_list),
                               ("outlook", self._outlook_list)):
            try:
                data, error = lister(self.limit)
            except Exception as exc:  # noqa: BLE001 - a read must never break the demo
                data, error = [], f"{type(exc).__name__}: {exc}"
            if error:
                self.last_errors[source] = str(error)
            else:
                self.last_errors.pop(source, None)
            for row in data or []:
                mapped = self._map(row, source)
                if mapped:
                    rows.append(mapped)
        rows.sort(key=lambda row: row["_ts"], reverse=True)
        self._cache = rows[: self.limit]
        return [self._public(row) for row in self._cache]

    def message(self, mail_id: str) -> Optional[dict[str, Any]]:
        target = str(mail_id)
        if not self._cache:
            self.messages()
        row = next((r for r in self._cache if r["id"] == target), None)
        if row is None:
            return None
        out = self._public(row)
        body = self._read_body(row["_source"], row["_raw"])
        if body:
            out["body"] = body
        return out

    # -- mapping -----------------------------------------------------------
    @staticmethod
    def _map(row: dict[str, Any], source: str) -> Optional[dict[str, Any]]:
        raw = str(row.get("id") or "").strip()
        if not raw:
            return None
        try:
            ts = float(row.get("ts") or 0.0)
        except (TypeError, ValueError):
            ts = 0.0
        return {
            "id": f"{source}:{raw}",
            "from": str(row.get("sender") or ""),
            "subject": str(row.get("subject") or "(no subject)"),
            "received": _iso(ts) or str(row.get("when") or ""),
            "body": str(row.get("snippet") or ""),
            "_source": source,
            "_raw": raw,
            "_ts": ts,
        }

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in row.items() if not key.startswith("_")}

    def _read_body(self, source: str, raw: str) -> str:
        reader = self._gmail_read if source == "gmail" else self._outlook_read
        try:
            return str(reader(raw) or "").strip()
        except Exception as exc:  # noqa: BLE001 - fall back to the listing preview
            self.last_errors[source] = f"read {raw}: {type(exc).__name__}: {exc}"
            return ""


def build_tenant(root: Optional[Any] = None, *,
                 limit: Optional[int] = None) -> MockM365:
    """The demo tenant: live when ``FREEDA_IHSAN_DEMO_LIVE`` is on, else the mock.

    ``limit`` caps how many recent messages the live reader returns (clamped by
    :class:`LiveInbox`); it is ignored by the mock, which has its own fixtures.
    Tests always get the mock (the flag is off unless a test sets it) and every
    live read is injectable through :class:`LiveInbox`.
    """
    if enabled():
        return LiveInbox(root=root, limit=limit if limit is not None else DEFAULT_LIMIT)
    return MockM365(root)