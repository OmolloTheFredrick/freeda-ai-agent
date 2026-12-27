"""The owner's Microsoft 365 calendars for the ``calendar`` tool.

Read-only by default: list the calendars (``o365_list_calendars``) and fetch the
events in a range (``o365_get_events``), through the one MCP session in
:mod:`m365_session`. The server returns JSON (events carry a full HTML body and
UTC times), so this module parses it once into plain rows and renders compact
local-time lines — subject · time · location · Teams — never the body.

Writes (``o365_create_event`` / ``o365_update_event``) are called by the tool
only after an approval card. office-connect has no delete-event tool. Owner-only;
behind ``FREEDA_OFFICE_365``.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from freeda_app.integrations import m365_session


def _epoch(value: Any) -> int:
    """A UTC timestamp ('2026-12-11 13:30:00') or date as an epoch; 0 if unparseable."""
    text = str(value or "").strip()
    if not text:
        return 0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return int(datetime.strptime(text, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    try:
        return int(datetime.strptime(text, "%Y-%m-%d").timestamp())
    except ValueError:
        return 0


def _hhmm(ts: int) -> str:
    return time.strftime("%H:%M", time.localtime(ts)) if ts else ""


def calendars_text() -> str:
    """The mailbox's calendars, one name per line."""
    raw = m365_session.call_text("o365_list_calendars", {})
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    rows = data.get("calendars") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return raw
    names = [str(c.get("name") or "(unnamed)") for c in rows if isinstance(c, dict)]
    return "\n".join(f"- {name}" for name in names) or "No calendars found."


def fetch_events(start_iso: str, end_iso: str, limit: int = 50) -> tuple[list[dict[str, Any]], str]:
    """Events between two ISO dates as rows, plus an error string.

    Each row: ``{id, subject, start, end, all_day, location, teams}`` (start/end
    are local epochs). Never raises.
    """
    try:
        count = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        count = 50
    try:
        raw = m365_session.call_text(
            "o365_get_events",
            {"start_date": start_iso, "end_date": end_iso, "limit": count})
    except Exception as exc:  # noqa: BLE001 - a read must never break the caller
        return [], f"{type(exc).__name__}: {exc}"
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return [], ""
    rows = data.get("events") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return [], ""
    out = []
    for event in rows:
        if not isinstance(event, dict):
            continue
        out.append({
            "id": str(event.get("id") or ""),
            "subject": str(event.get("subject") or "(no subject)"),
            "start": _epoch(event.get("start_time")),
            "end": _epoch(event.get("end_time")),
            "all_day": bool(event.get("is_all_day")),
            "location": str(event.get("location") or ""),
            "teams": bool(event.get("is_online_meeting") or event.get("online_meeting_url")),
        })
    return out, ""


def events_text(start_iso: str, end_iso: str, limit: int = 50) -> str:
    """The events as compact lines (subject · time · location · Teams)."""
    rows, error = fetch_events(start_iso, end_iso, limit)
    if error:
        return error
    if not rows:
        return "No Outlook events in this range."
    return "\n".join(_line(row) for row in rows)


def _line(row: dict[str, Any]) -> str:
    start = row["start"]
    day = time.strftime("%a %d %b", time.localtime(start)) if start else ""
    prefix = f"{day} " if (day and day != _day_today()) else ""
    if row["all_day"]:
        when = "All day" if start else ""
    else:
        when = f"{_hhmm(row['start'])}–{_hhmm(row['end'])}"
    tags = [t for t in (row["location"], "Teams" if row["teams"] else "") if t]
    line = f"- {prefix}{when} {row['subject']}"
    return line + ("  (" + " · ".join(tags) + ")" if tags else "")


def _day_today() -> str:
    return time.strftime("%a %d %b", time.localtime(time.time()))


# -- writes (the tool runs these only after an approval card) ---------------
def create_event(*, subject: str, start_iso: str, end_iso: str,
                 body: str = "", location: str = "", all_day: bool = False) -> str:
    payload: dict[str, Any] = {"subject": subject, "start": start_iso, "end": end_iso}
    if body:
        payload["body"] = body
    if location:
        payload["location"] = location
    if all_day:
        payload["is_all_day"] = True
    return m365_session.call_text("o365_create_event", payload)


def update_event(*, event_id: str, **fields: Any) -> str:
    payload: dict[str, Any] = {"event_id": event_id}
    payload.update({k: v for k, v in fields.items() if v not in (None, "")})
    return m365_session.call_text("o365_update_event", payload)
