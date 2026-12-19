"""Read-only Google Calendar: events between two dates, as plain rows.

The ``calendar`` tool and the Home Calendar & Meetings widget read Google Calendar
through here (CAL2, plan §5 of ``docs/CALENDAR_PLAN.md``; decision 0198). It is
read-only — it pulls events and never writes back to Google. Behind
``FREEDA_GOOGLE_CALENDAR`` (default off) and owner-only, like the Outlook path.
Never raises: a failure returns ``([], "<reason>")``.

Rows: ``{id, subject, start, end, all_day, location, meet}`` where ``start``/``end``
are local epochs. ``meet`` is true when the event has a Google Meet link.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Optional

#: The Home/tool flag for Google Calendar. Off by default (flags default to off).
ENV_FLAG = "FREEDA_GOOGLE_CALENDAR"
_TRUE = {"1", "true", "yes", "on"}

#: A widget never needs a long list; keep the API call bounded.
MAX_LIMIT = 50

#: Which calendar to read: the owner's main calendar.
CALENDAR_ID = "primary"


def enabled() -> bool:
    """True when Google Calendar reads are turned on (``FREEDA_GOOGLE_CALENDAR``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def available() -> bool:
    """True when the saved Google sign-in carries the ``calendar.readonly`` scope."""
    try:
        from freeda_app.integrations import gmail_client

        return gmail_client.calendar_configured()
    except Exception:  # noqa: BLE001 - an unimportable client is simply unavailable
        return False


def setup_hint() -> str:
    """A short, actionable reason Google Calendar cannot be read yet. Never raises."""
    try:
        from freeda_app.integrations import gmail_client

        return gmail_client.calendar_setup_hint()
    except Exception as exc:  # noqa: BLE001 - a missing client must not break a caller
        return f"Google Calendar is unavailable: {type(exc).__name__}"


def _date_bounds(date_iso: str, *, end: bool) -> str:
    """A ``YYYY-MM-DD`` as an RFC3339 local datetime (start of day / end of day)."""
    text = str(date_iso or "").strip()[:10]
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        day = datetime.now()
    day = (day.replace(hour=23, minute=59, second=59) if end
           else day.replace(hour=0, minute=0, second=0))
    return day.astimezone().isoformat()


def _epoch(value: Any) -> int:
    """A Google ``date`` ('YYYY-MM-DD') or ``dateTime`` (RFC3339) as a local epoch."""
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        if len(text) == 10:
            return int(datetime.strptime(text, "%Y-%m-%d").timestamp())
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def _service():
    """The Calendar v3 service, built and cached by :mod:`gmail_client`."""
    from freeda_app.integrations import gmail_client

    return gmail_client.build_calendar_service()


def fetch_events(start_iso: str, end_iso: str, limit: int = 50, *, service=None
                 ) -> tuple[list[dict[str, Any]], str]:
    """Events between two ``YYYY-MM-DD`` dates, plus an error string. Never raises.

    Recurrences are expanded (``singleEvents=True``, ordered by start time).
    ``service`` is injectable for tests.
    """
    try:
        count = max(1, min(int(limit), MAX_LIMIT))
    except (TypeError, ValueError):
        count = 50
    try:
        svc = service or _service()
        resp = svc.events().list(
            calendarId=CALENDAR_ID,
            timeMin=_date_bounds(start_iso, end=False),
            timeMax=_date_bounds(end_iso, end=True),
            singleEvents=True,
            orderBy="startTime",
            maxResults=count,
        ).execute()
    except Exception as exc:  # noqa: BLE001 - a read must never break the caller
        return [], f"{type(exc).__name__}: {exc}"

    items = resp.get("items") if isinstance(resp, dict) else None
    rows: list[dict[str, Any]] = []
    for event in (items or []):
        if not isinstance(event, dict):
            continue
        start = event.get("start") or {}
        end = event.get("end") or {}
        all_day = "date" in start and "dateTime" not in start
        rows.append({
            "id": str(event.get("id") or ""),
            "subject": str(event.get("summary") or "(no subject)"),
            "start": _epoch(start.get("dateTime") or start.get("date")),
            "end": _epoch(end.get("dateTime") or end.get("date")),
            "all_day": bool(all_day),
            "location": str(event.get("location") or ""),
            "meet": bool(event.get("hangoutLink") or event.get("conferenceData")),
        })
    return rows, ""


def _line(row: dict[str, Any]) -> str:
    import time

    start = int(row.get("start") or 0)
    day = time.strftime("%a %d %b", time.localtime(start)) if start else ""
    prefix = f"{day} " if (day and day != time.strftime("%a %d %b", time.localtime())) else ""
    if row.get("all_day"):
        when = "All day"
    else:
        when = time.strftime("%H:%M", time.localtime(start))
        if row.get("end"):
            when += "–" + time.strftime("%H:%M", time.localtime(int(row["end"])))
    bits = [prefix + when, str(row.get("subject") or "")]
    if row.get("location"):
        bits.append(str(row["location"]))
    if row.get("meet"):
        bits.append("Google Meet")
    return " · ".join(bit for bit in bits if bit)


def events_text(start_iso: str, end_iso: str, limit: int = 50) -> str:
    """The events as compact lines (time · subject · location · Meet)."""
    rows, error = fetch_events(start_iso, end_iso, limit)
    if error:
        return f"failed: {error}"
    if not rows:
        return "No events in that window."
    return "\n".join(_line(row) for row in rows)