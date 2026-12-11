"""The owner's Microsoft 365 calendars for the ``calendar`` tool.

Read-only: list the calendars (``o365_list_calendars``) and the events in a
range (``o365_get_events``), through the one MCP session in :mod:`m365_session`.
The server returns JSON (events carry a full HTML body), so this module renders
compact lines — subject · time · location · Teams — and never prints the body.
Writes (create / update events) are a later slice, behind the approval card.
Owner-only; behind ``FREEDA_OFFICE_365``.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import m365_session


def _clock(value: Any) -> str:
    """A UTC timestamp ('2026-12-11 13:30:00') as local HH:MM, or a bare date."""
    text = str(value or "").strip()
    if not text:
        return ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            when = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        return when.astimezone().strftime("%H:%M")
    return text[:10]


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


def events_text(start_iso: str, end_iso: str, limit: int = 50) -> str:
    """Events between two ISO dates, as compact lines (no body)."""
    try:
        count = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        count = 50
    raw = m365_session.call_text(
        "o365_get_events",
        {"start_date": start_iso, "end_date": end_iso, "limit": count},
    )
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    rows = data.get("events") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows:
        return "No Outlook events in this range."
    lines = []
    for event in rows:
        if not isinstance(event, dict):
            continue
        subject = str(event.get("subject") or "(no subject)")
        if event.get("is_all_day"):
            when = _clock(event.get("start_time"))
        else:
            when = f"{_clock(event.get('start_time'))}–{_clock(event.get('end_time'))}"
        tags = []
        if event.get("is_all_day"):
            tags.append("all-day")
        location = str(event.get("location") or "").strip()
        if location:
            tags.append(location)
        if event.get("is_online_meeting") or event.get("online_meeting_url"):
            tags.append("Teams")
        line = f"- {when} {subject}"
        if tags:
            line += "  (" + " · ".join(tags) + ")"
        lines.append(line)
    return "\n".join(lines) or "No Outlook events in this range."