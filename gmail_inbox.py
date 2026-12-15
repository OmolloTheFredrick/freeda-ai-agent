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
from typing import Any, Optional

import gmail_client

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


def enabled() -> bool:
    """True when the Home inbox widget is turned on (``FREEDA_HOME_INBOX``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def available() -> bool:
    """True when Gmail is authorized and usable. Never raises."""
    try:
        import gmail_client

        return gmail_client.is_configured()
    except Exception:  # noqa: BLE001 - an unimportable client is simply unavailable
        return False


def setup_hint() -> str:
    """A short, actionable reason Gmail cannot be read yet. Never raises."""
    try:
        import gmail_client

        return gmail_client.setup_hint()
    except Exception as exc:  # noqa: BLE001 - a missing client must not break Home
        return f"Gmail is unavailable: {type(exc).__name__}"


def _users(service):
    """The ``users()`` resource for a service object, a factory, or the real one."""
    if callable(service):
        return service().users()
    if service is not None:
        return service.users()
    import gmail_client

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


def fetch(limit: int = 5, query: str = "", *, service=None) -> tuple[list[dict[str, Any]], str]:
    """List the newest matching threads as rows, plus an error string.

    Each row is ``{id, sender, subject, snippet, when, ts, read}`` (metadata only,
    no message bodies). Retries once on a transient failure (a stalled Gmail read).
    Never raises: a failure returns ``([], "<reason>")``, and a rejected sign-in
    returns ``([], REAUTH_HINT)``.
    """
    try:
        count = max(1, min(int(limit or 5), MAX_LIMIT))
    except (TypeError, ValueError):
        count = 5
    q = str(query or DEFAULT_QUERY)
    last = ""
    for _ in range(_FETCH_ATTEMPTS):
        try:
            users = _users(service)
            listing = users.messages().list(userId="me", q=q, maxResults=count).execute()
            rows: list[dict[str, Any]] = []
            for message in (listing.get("messages") or []):
                mid = message.get("id")
                if not mid:
                    continue
                full = users.messages().get(
                    userId="me", id=mid, format="metadata",
                    metadataHeaders=["From", "Subject", "Date"],
                ).execute()
                payload = full.get("payload") or {}
                date = _header(payload, "Date")
                rows.append({
                    "id": str(mid),
                    "sender": _header(payload, "From"),
                    "subject": _header(payload, "Subject") or "(no subject)",
                    "snippet": str(full.get("snippet") or ""),
                    "when": date,
                    "ts": _epoch(date),
                    "read": "UNREAD" not in (full.get("labelIds") or []),
                })
            return rows, ""
        except gmail_client.ReauthRequired:
            # A revoked/expired sign-in will not fix itself on retry; surface the
            # reconnect hint as the reason so the widget can show it verbatim.
            return [], REAUTH_HINT
        except Exception as exc:  # noqa: BLE001 - a read must never break the caller
            last = f"{type(exc).__name__}: {exc}"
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
