"""Read-only Gmail inbox: the newest unread threads, as plain rows.

The Home inbox widget and the ``recent_updates`` email source both read mail
through here, so there is one list-and-get implementation. It never sends,
labels or otherwise changes the mailbox — that stays in ``gmail_tool`` behind
the approval card — and it never raises: a failure comes back as an empty list
and a short reason.

The feature is behind ``FREEDA_HOME_INBOX`` (default off); :func:`enabled`
reports it. ``gmail_client`` owns authorization; this module only reads.
"""
from __future__ import annotations

import os
import threading
from typing import Any, Optional

from freeda_app.integrations import gmail_client

#: The Home inbox flag. Off means the widget keeps its demo body.
ENV_FLAG = "FREEDA_HOME_INBOX"
_TRUE = {"1", "true", "yes", "on"}

#: Shown by the widget when the saved Gmail sign-in was rejected (see
#: :class:`gmail_client.ReauthRequired`): re-running ``auth`` is the only fix.
REAUTH_HINT = gmail_client.REAUTH_HINT

#: Newest unread inbox mail. The owner chose this over the needs-action
#: heuristic in ``recent_updates.EMAIL_NEEDS_ACTION_QUERY`` (2026-12-11).
DEFAULT_QUERY = "in:inbox is:unread"

#: A widget never needs a long list; keep the API call bounded.
MAX_LIMIT = 25
#: One retry absorbs a transient socket read (a stalled Gmail call now times out;
#: the second attempt usually succeeds).
_FETCH_ATTEMPTS = 2

#: One Gmail read at a time, process-wide. ``gmail_client`` keeps a single
#: long-lived ``httplib2`` connection that is not thread-safe, so the Home
#: refresh, the notices loop and the email source would otherwise use it at the
#: same time and trip an SSL "record layer failure". Serialising the reads
#: removes that race (and the retry below rebuilds a fresh one after a failure).
_FETCH_LOCK = threading.Lock()

#: Gmail accepts at most 100 sub-requests in one batch; the widget wants far fewer.
_BATCH_LIMIT = 100
_METADATA_HEADERS = ["From", "Subject", "Date"]


def enabled() -> bool:
    """True when the Home inbox widget is turned on (``FREEDA_HOME_INBOX``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def available() -> bool:
    """True when Gmail is authorized and usable. Never raises."""
    try:
        from freeda_app.integrations import gmail_client

        return gmail_client.is_configured()
    except Exception:  # noqa: BLE001 - an unimportable client is simply unavailable
        return False


def setup_hint() -> str:
    """A short, actionable reason Gmail cannot be read yet. Never raises."""
    try:
        from freeda_app.integrations import gmail_client

        return gmail_client.setup_hint()
    except Exception as exc:  # noqa: BLE001 - a missing client must not break Home
        return f"Gmail is unavailable: {type(exc).__name__}"


def _users(service):
    """The ``users()`` resource for a service object, a factory, or the real one."""
    if callable(service):
        return service().users()
    if service is not None:
        return service.users()
    from freeda_app.integrations import gmail_client

    return gmail_client.build_service().users()


def _header(payload: dict, name: str) -> str:
    for row in (payload.get("headers") or []):
        if str(row.get("name", "")).lower() == name.lower():
            return str(row.get("value", ""))
    return ""


def _epoch(date_header: str) -> float:
    """The Date header as an epoch, or 0.0 when it cannot be parsed."""
    if not date_header:
        return 0.0
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(date_header).timestamp()
    except Exception:  # noqa: BLE001 - a bad date only loses the "age" label
        return 0.0


def _row(full: dict[str, Any], mid: str) -> dict[str, Any]:
    """One metadata ``get`` response as a widget row."""
    payload = full.get("payload") or {}
    date = _header(payload, "Date")
    return {
        "id": str(mid),
        "sender": _header(payload, "From"),
        "subject": _header(payload, "Subject") or "(no subject)",
        "snippet": str(full.get("snippet") or ""),
        "when": date,
        "ts": _epoch(date),
        "read": "UNREAD" not in (full.get("labelIds") or []),
    }


def _metadata_get(users, mid: str):
    return users.messages().get(userId="me", id=mid, format="metadata",
                                metadataHeaders=_METADATA_HEADERS)


def _rows_batch(users, ids: list[str]) -> list[dict[str, Any]]:
    """Fetch every message's metadata in **one** batched HTTP request.

    Gmail's JSON batch endpoint takes many sub-requests in a single round-trip, so
    the widget reads one request instead of one per message. A sub-request that
    fails alone is skipped; a failure of the batch itself raises, so the caller's
    retry (with a rebuilt client) handles it.
    """
    found: dict[str, dict] = {}

    def _callback(request_id, response, exception):
        if exception is None and response is not None:
            found[str(request_id)] = response

    batch = users.new_batch_http_request(callback=_callback)
    for mid in ids:
        batch.add(_metadata_get(users, mid), request_id=mid)
    batch.execute()
    return [_row(found[mid], mid) for mid in ids if mid in found]


def _rows_sequential(users, ids: list[str]) -> list[dict[str, Any]]:
    return [_row(
        users.messages().get(userId="me", id=mid, format="metadata",
                             metadataHeaders=_METADATA_HEADERS).execute(), mid)
        for mid in ids]


def _messages_metadata(users, ids: list[str]) -> list[dict[str, Any]]:
    """Rows for ``ids``, batched when the service supports it, else one get each."""
    if not ids:
        return []
    if callable(getattr(users, "new_batch_http_request", None)) and len(ids) <= _BATCH_LIMIT:
        return _rows_batch(users, ids)
    return _rows_sequential(users, ids)


def fetch(limit: int = 5, query: str = "", *, service=None) -> tuple[list[dict[str, Any]], str]:
    """List the newest matching threads as rows, plus an error string.

    Each row is ``{id, sender, subject, snippet, when, ts, read}`` (metadata only,
    no message bodies). Reads are serialised process-wide and retried once: on a
    transport failure (SSL/connection or a stalled read) the cached Gmail client
    is rebuilt, so the second attempt opens a fresh connection instead of reusing
    a dead keep-alive socket. Never raises: a failure returns ``([], "<reason>")``,
    and a rejected sign-in returns ``([], REAUTH_HINT)``.
    """
    try:
        count = max(1, min(int(limit or 5), MAX_LIMIT))
    except (TypeError, ValueError):
        count = 5
    q = str(query or DEFAULT_QUERY)
    last = ""
    with _FETCH_LOCK:
        for _ in range(_FETCH_ATTEMPTS):
            try:
                users = _users(service)
                listing = users.messages().list(
                    userId="me", q=q, maxResults=count).execute()
                ids = [str(m["id"]) for m in (listing.get("messages") or [])
                       if m.get("id")]
                return _messages_metadata(users, ids), ""
            except gmail_client.ReauthRequired:
                # A revoked/expired sign-in will not fix itself on retry; surface
                # the reconnect hint so the widget can show it verbatim.
                return [], REAUTH_HINT
            except Exception as exc:  # noqa: BLE001 - a read must never break the caller
                last = f"{type(exc).__name__}: {exc}"
                # A stale keep-alive socket does not recover by itself; drop the
                # cached client so the retry builds a fresh one. A caller-supplied
                # service is left alone (it owns its own lifecycle).
                if service is None:
                    gmail_client.reset_service()
    return [], last


def items(limit: int = 5, query: str = "", *, service=None) -> list[dict[str, Any]]:
    """The rows only; a failure is an empty list (see :func:`fetch` for the reason)."""
    return fetch(limit=limit, query=query, service=service)[0]


def error_note(error: str) -> str:
    """A short, user-facing note for a Gmail read failure.

    A rejected sign-in (:data:`REAUTH_HINT`) is actionable, so it is shown verbatim
    as a "reconnect" hint; any other failure keeps its reason after a label.
    """
    text = str(error or "")
    if text == REAUTH_HINT:
        return text
    return "Could not read Gmail: " + text
