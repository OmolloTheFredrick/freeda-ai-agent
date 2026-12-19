"""Tool adapter for the owner's calendar (Home Calendar & Meetings widget).

Events live in :mod:`freeda_core.calendar`; the agenda also reads due reminders
and open task deadlines at render time, so nothing is duplicated. The tool adds,
edits, deletes and reads events, and ``today``/``upcoming``/``list`` show the
merged agenda.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.integrations import m365_calendar
from freeda_app.integrations import m365_session
from freeda_app.integrations import google_calendar
from freeda_core import access
from freeda_core import calendar as store


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _when(args: dict, key: str = "start") -> Optional[int]:
    """A time from ``key`` (epoch, ISO 8601, date or clock) or in_* offsets."""
    raw = args.get(key)
    if raw not in (None, ""):
        text = str(raw).strip()
        try:
            return int(float(text))
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
                try:
                    dt = datetime.strptime(text, fmt).replace(hour=9, minute=0)
                    break
                except ValueError:
                    continue
            else:
                dt = None
            if dt is None:
                for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p"):
                    try:
                        clock = datetime.strptime(text, fmt)
                        break
                    except ValueError:
                        continue
                else:
                    raise ValueError(
                        f"could not read {key} from {raw!r}; use ISO 8601, "
                        "YYYY-MM-DD, HH:MM or epoch") from None
                now = datetime.now()
                dt = now.replace(hour=clock.hour, minute=clock.minute,
                                 second=0, microsecond=0)
                if dt.timestamp() <= now.timestamp():
                    dt = dt + timedelta(days=1)
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return int(dt.timestamp())
    for name, minutes in (("in_days", 1440), ("in_hours", 60), ("in_minutes", 1)):
        value = args.get(name)
        if key == "start" and value not in (None, ""):
            return int(time.time()) + int(float(value)) * minutes * 60
    return None


def _day_label(epoch: Any) -> str:
    try:
        return datetime.fromtimestamp(int(epoch)).strftime("%a %d %b")
    except (TypeError, ValueError):
        return ""


def _human(epoch: Any, *, clock_only: bool = False) -> str:
    try:
        stamp = int(epoch)
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(stamp).strftime("%H:%M" if clock_only else "%a %d %b, %H:%M")


def _line(row: dict[str, Any]) -> str:
    start = row.get("start")
    day = _day_label(start)
    prefix = f"{day} " if (day and day != _day_label(time.time())) else ""
    when = "All day" if row.get("all_day") else _human(start, clock_only=True)
    label = {"event": "Event", "reminder": "Reminder", "task": "Task"}[row["kind"]]
    extra = []
    if row.get("end") and not row.get("all_day"):
        extra.append(_human(row["end"], clock_only=True))
    if row.get("detail"):
        extra.append(str(row["detail"]))
    tail = f" ({', '.join(extra)})" if extra else ""
    return f"- {prefix}{when} [{label}] {row['title']}{tail}"


def _source(args: dict) -> str:
    """Which calendars a read covers: local, outlook, google, or all (default)."""
    src = str(args.get("source") or "").strip().lower()
    return src if src in ("local", "outlook", "google", "all") else "all"


def _google_gate() -> str:
    """Why the Google source cannot run, or "" when it can."""
    if not google_calendar.enabled():
        return "Google Calendar is off (FREEDA_GOOGLE_CALENDAR=0)."
    if not google_calendar.available():
        return google_calendar.setup_hint() or "Google Calendar is not connected."
    return ""


def _range_for(action: str, args: dict) -> tuple[str, str]:
    """The ISO date range (start, end) an action covers, for the M365 query."""
    now = time.time()
    if action == "upcoming":
        days = max(1, int(float(args.get("days") or 7)))
        start, end = now, now + days * 86400
    elif action == "list":
        raw = str(args.get("date") or "").strip().lower()
        days = max(1, int(float(args.get("days") or 1)))
        anchor = now if raw in ("", "today") else (_when({"start": raw}) or now)
        start, end = store.day_bounds(anchor)
        end = end + (days - 1) * 86400
    else:
        start, end = store.day_bounds(now)

    def iso(ts: float) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(ts))

    return iso(start), iso(end)


def _iso_local(ts: int) -> str:
    """An epoch as a local ISO 8601 datetime (with offset) for the M365 API."""
    return datetime.fromtimestamp(int(ts)).astimezone().isoformat()


class CalendarTool(BaseTool):
    name = "calendar"
    description = (
        "The owner's calendar and agenda, shown in the workspace Home Calendar & "
        "Meetings widget. Events are stored; the agenda also includes reminders "
        "that fall due and open task deadlines (read at render time, not copied). "
        "Actions: add (title; start=ISO 8601, YYYY-MM-DD, HH:MM or epoch, or "
        "in_minutes/in_hours/in_days; duration_minutes (60); all_day; location; "
        "link; notes), edit (id plus any field), delete (id), today, upcoming "
        "(days=7), list (date=today|YYYY-MM-DD, days=1), calendars (list the "
        "Microsoft 365 calendars). source=local|outlook|google|all (default all) "
        "also reads the Microsoft 365 calendars (owner-only, FREEDA_OFFICE_365) and "
        "Google Calendar (owner-only, FREEDA_GOOGLE_CALENDAR, read-only); "
        "source=outlook on add/edit writes an Outlook event, behind an approval card."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string",
                       "enum": ["add", "edit", "delete", "today", "upcoming", "list",
                                "calendars"]},
            "source": {"type": "string", "enum": ["local", "outlook", "google", "all"],
                       "description": ("Which calendars a read covers (default all): "
                                       "local, outlook (Microsoft 365), google "
                                       "(Google Calendar), or all.")},
            "id": {"type": "string", "description": "Event id (edit/delete)."},
            "title": {"type": "string"},
            "start": {"type": "string", "description": "ISO 8601, YYYY-MM-DD, HH:MM or epoch."},
            "end": {"type": "string", "description": "ISO 8601, YYYY-MM-DD, HH:MM or epoch."},
            "duration_minutes": {"type": "number", "description": "Length in minutes (default 60)."},
            "all_day": {"type": "boolean"},
            "location": {"type": "string"},
            "link": {"type": "string", "description": "Join URL."},
            "notes": {"type": "string"},
            "date": {"type": "string", "description": "list: today or YYYY-MM-DD."},
            "days": {"type": "number", "description": "upcoming/list: number of days."},
            "in_minutes": {"type": "number"},
            "in_hours": {"type": "number"},
            "in_days": {"type": "number"},
        },
        "required": ["action"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        try:
            if action == "calendars":
                return await self._calendars()
            source = _source(args)
            if action in ("add", "edit", "delete") and source == "google":
                return ToolResult.text(
                    "Google Calendar is read-only here; Freeda does not write back "
                    "to Google.", is_error=True)
            if action in ("add", "edit", "delete") and source == "outlook":
                return await self._outlook_write(action, args)
            if action in ("today", "upcoming", "list") and source != "local":
                return await self._agenda(action, args, source)
            return self._run(action, args)
        except PermissionError as exc:
            return ToolResult.text(str(exc), is_error=True)
        except (ValueError, KeyError) as exc:
            return ToolResult.text(str(exc), is_error=True)

    @staticmethod
    async def _calendars() -> ToolResult:
        gate = m365_session.gate()
        if gate:
            return ToolResult.text(gate, is_error=True)
        text = await asyncio.to_thread(m365_calendar.calendars_text)
        return ToolResult.text("Microsoft 365 calendars:\n" + text)

    async def _agenda(self, action: str, args: dict, source: str) -> ToolResult:
        """The local agenda, the Outlook/Google events, or all (the common place)."""
        parts: list[str] = []
        if source in ("local", "all"):
            parts.append(self._run(action, args).content[0]["text"])
        if source in ("outlook", "all"):
            gate = m365_session.gate()
            if source == "outlook" and gate:
                return ToolResult.text(gate, is_error=True)
            if not gate:
                text = await self._external_text(action, args, m365_calendar)
                parts.append("Outlook:\n" + text)
        if source in ("google", "all"):
            gate = _google_gate()
            if source == "google" and gate:
                return ToolResult.text(gate, is_error=True)
            if not gate:
                text = await self._external_text(action, args, google_calendar)
                parts.append("Google:\n" + text)
        return ToolResult.text("\n\n".join(p for p in parts if p))

    @staticmethod
    async def _external_text(action: str, args: dict, module) -> str:
        """One external source's agenda text; a failure must not blank the rest."""
        start, end = _range_for(action, args)
        try:
            return await asyncio.to_thread(module.events_text, start, end)
        except Exception as exc:  # noqa: BLE001 - one source must not blank the rest
            return f"failed: {type(exc).__name__}: {exc}"

    async def _outlook_write(self, action: str, args: dict) -> ToolResult:
        """Create/update an Outlook event, behind an approval card (delete: none)."""
        gate = m365_session.gate()
        if gate:
            return ToolResult.text(gate, is_error=True)
        if action == "delete":
            return ToolResult.text(
                "Outlook event delete is not available (office-connect has no "
                "delete-event tool).", is_error=True)
        title = str(args.get("title") or args.get("text") or "").strip()

        if action == "add":
            start = _when(args)
            if not title or start is None:
                return ToolResult.text("add needs a title and a start time", is_error=True)
            end = _when(args, "end") or start + int(float(args.get("duration_minutes") or 60) * 60)
            summary = (f"Add '{title}' {_human(start)}–{_human(end, clock_only=True)} "
                       "to the Outlook calendar")
            ok, reason = await self._approve(
                title="Freeda wants to add an Outlook event",
                summary=summary, meta=[{"label": "Account", "value": "Outlook",
                                        "icon": "calendar"}],
                approve="Add event", kind="office_calendar")
            if not ok:
                return ToolResult.text(f"Not added: {reason}.")
            text = await asyncio.to_thread(
                m365_calendar.create_event, subject=title,
                start_iso=_iso_local(start), end_iso=_iso_local(end),
                body=str(args.get("notes") or ""), location=str(args.get("location") or ""),
                all_day=bool(args.get("all_day")))
            return ToolResult.text(f"Added Outlook event '{title}'. {text}")

        eid = str(args.get("id") or "").strip()
        if not eid:
            return ToolResult.text("edit needs an id", is_error=True)
        summary = f"Update the Outlook event {eid}"
        ok, reason = await self._approve(
            title="Freeda wants to update an Outlook event",
            summary=summary, meta=[{"label": "Account", "value": "Outlook", "icon": "calendar"},
                                   {"label": "Event", "value": eid[:24], "icon": "calendar"}],
            approve="Update", kind="office_calendar")
        if not ok:
            return ToolResult.text(f"Not updated: {reason}.")
        fields: dict[str, Any] = {}
        if args.get("title") not in (None, ""):
            fields["subject"] = str(args["title"])
        if _when(args) is not None:
            fields["start"] = _iso_local(_when(args))
        if _when(args, "end") is not None:
            fields["end"] = _iso_local(_when(args, "end"))
        if args.get("notes") not in (None, ""):
            fields["body"] = str(args["notes"])
        if args.get("location") not in (None, ""):
            fields["location"] = str(args["location"])
        if args.get("all_day") is not None:
            fields["is_all_day"] = bool(args["all_day"])
        text = await asyncio.to_thread(m365_calendar.update_event, event_id=eid, **fields)
        return ToolResult.text(f"Updated Outlook event {eid}. {text}")

    @staticmethod
    async def _approve(*, title: str, summary: str, meta: list,
                       approve: str, kind: str) -> tuple[bool, str]:
        from freeda_app.runtime import approvals

        decision = await asyncio.to_thread(
            approvals.request_approval, title=title, message=summary, code=summary,
            meta=meta, question=summary, approve_label=approve, deny_label="Cancel",
            kind=kind)
        return bool(decision.approved), str(getattr(decision, "reason", ""))

    @staticmethod
    def _run(action: str, args: dict) -> ToolResult:
        principal = _principal()
        if action == "add":
            title = str(args.get("title") or args.get("text") or "").strip()
            if not title:
                return ToolResult.text("add needs a title", is_error=True)
            start = _when(args)
            if start is None:
                return ToolResult.text("add needs a start time", is_error=True)
            event = store.add(
                principal, title, start,
                end=_when(args, "end"),
                duration_minutes=args.get("duration_minutes"),
                all_day=bool(args.get("all_day")),
                location=str(args.get("location") or ""),
                link=str(args.get("link") or ""),
                notes=str(args.get("notes") or ""))
            return ToolResult.text(
                f"Event {event['id']} {_human(event['start'])}–"
                f"{_human(event['end'], clock_only=True)}: {event['title']}")
        if action == "edit":
            eid = str(args.get("id") or "").strip()
            if not eid:
                return ToolResult.text("edit needs an id", is_error=True)
            event = store.edit(
                principal, eid,
                title=(str(args["title"]) if args.get("title") not in (None, "") else None),
                start=_when(args), end=_when(args, "end"),
                duration_minutes=args.get("duration_minutes"),
                all_day=(bool(args["all_day"]) if args.get("all_day") is not None else None),
                location=(str(args["location"]) if args.get("location") is not None else None),
                link=(str(args["link"]) if args.get("link") is not None else None),
                notes=(str(args["notes"]) if args.get("notes") is not None else None))
            return ToolResult.text(f"Updated event {event['id']}: {event['title']}")
        if action == "delete":
            eid = str(args.get("id") or "").strip()
            if not eid:
                return ToolResult.text("delete needs an id", is_error=True)
            return ToolResult.text(f"Deleted event {eid}" if store.delete(principal, eid)
                                   else f"No event {eid!r}")
        if action in ("today", ""):
            rows = store.today()
            return ToolResult.text(CalendarTool._agenda_text("Today", rows))
        if action == "upcoming":
            days = int(float(args.get("days") or 7))
            rows = store.upcoming(days)
            return ToolResult.text(CalendarTool._agenda_text(f"Next {days} days", rows))
        if action == "list":
            raw = str(args.get("date") or "").strip().lower()
            days = max(1, int(float(args.get("days") or 1)))
            if raw in ("", "today"):
                start, end = store.day_bounds(time.time())
            else:
                anchor = _when({"start": raw})
                start, end = store.day_bounds(anchor)
            end = end + (days - 1) * 86400
            rows = store.agenda(start, end)
            return ToolResult.text(CalendarTool._agenda_text(_day_label(start), rows))
        return ToolResult.text(f"Unknown action {action!r}", is_error=True)

    @staticmethod
    def _agenda_text(heading: str, rows: list[dict[str, Any]]) -> str:
        counts = {"event": 0, "reminder": 0, "task": 0}
        for row in rows:
            counts[row["kind"]] = counts.get(row["kind"], 0) + 1
        head = (f"{heading}: {len(rows)} item(s) — {counts['event']} event(s), "
                f"{counts['reminder']} reminder(s), {counts['task']} task(s)")
        if not rows:
            return head + "\nNothing scheduled."
        return head + "\n" + "\n".join(_line(row) for row in rows[:80])