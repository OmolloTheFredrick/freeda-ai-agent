"""Owner calendar: events, plus an agenda that reuses reminders and tasks.

The ``calendar`` tool manages the events; the Home view's Calendar & Meetings
widget renders the agenda. An agenda row comes from one of three stores:

- **events** in this module (``<home>/principals/owner/calendar.json``);
- **reminders** whose due time falls in the range (`freeda_core.reminders`);
- **tasks** with an open status and a due time in the range (`freeda_core.tasks`).

That is the "reuse" rule: the calendar never copies reminder/task rows into its
own file, it reads them at render time, so completing or editing them in their
own widget stays the single source of truth.

Standard library only.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from . import paths, redact

MAX_EVENTS = 500
MAX_TEXT = 280
MAX_NOTES = 2000
DEFAULT_DURATION_MINUTES = 60
DAY = 86_400
#: The shortest block a task/reminder occupies on the agenda (Home widget floor).
MIN_BLOCK_MINUTES = 15


def _block_minutes(row: dict[str, Any]) -> int:
    """A task/reminder's agenda-block minutes, floored at :data:`MIN_BLOCK_MINUTES`."""
    try:
        return max(MIN_BLOCK_MINUTES, int(row.get("duration_minutes")))
    except (TypeError, ValueError):
        return MIN_BLOCK_MINUTES


def calendar_path() -> Path:
    """The owner's events file; overridable so tests never write the real one."""
    override = os.environ.get("FREEDA_CALENDAR_PATH")
    if override:
        return Path(override).expanduser()
    return paths.principal_root("owner") / "calendar.json"


def _clean(text: Any, limit: int) -> str:
    try:
        safe, _counts = redact.redact(str(text or ""))
    except Exception:  # noqa: BLE001 - never fail a write over redaction
        safe = str(text or "")
    return " ".join(safe.split())[:limit].strip()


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
        raise PermissionError("only the owner may manage the calendar")


def _read() -> list[dict[str, Any]]:
    try:
        data = json.loads(calendar_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("events", [])
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _write(rows: list[dict[str, Any]]) -> None:
    paths.write_private(calendar_path(),
                        json.dumps({"version": 1, "events": rows[-MAX_EVENTS:]},
                                   indent=2) + "\n")


def _find(rows: list[dict[str, Any]], eid: Any) -> int:
    target = str(eid or "").strip()
    for index, item in enumerate(rows):
        if str(item.get("id")) == target:
            return index
    return -1


def _epoch(value: Any, what: str = "a time") -> int:
    if value is None or value == "":
        raise ValueError(f"{what} is required")
    try:
        return int(float(value))
    except (TypeError, ValueError):
        raise ValueError(f"could not read {what} from {value!r}") from None


def _now(now: Optional[float]) -> int:
    return int(now if now is not None else time.time())


def _end_for(start: int, end: Any, duration_minutes: Any, all_day: bool) -> int:
    if end not in (None, ""):
        return _epoch(end, "an end time")
    minutes = duration_minutes
    if minutes in (None, ""):
        minutes = DAY / 60 if all_day else DEFAULT_DURATION_MINUTES
    return start + int(float(minutes) * 60)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------
def add(principal: Any, title: str, start: Any, *, end: Any = None,
        duration_minutes: Any = None, all_day: bool = False, location: str = "",
        link: str = "", notes: str = "", source: str = "",
        now: Optional[float] = None) -> dict[str, Any]:
    """Add one event. ``end`` wins over ``duration_minutes`` when both are given."""
    _owner_only(principal)
    clean = _clean(title, MAX_TEXT)
    if not clean:
        raise ValueError("an event needs a title")
    start_ts = _epoch(start, "a start time")
    end_ts = _end_for(start_ts, end, duration_minutes, all_day)
    if end_ts <= start_ts:
        raise ValueError("an event must end after it starts")
    ts = _now(now)
    event = {
        "id": "e_" + uuid.uuid4().hex[:10],
        "title": clean,
        "start": start_ts,
        "end": end_ts,
        "all_day": bool(all_day),
        "location": _clean(location, 120),
        "link": str(link or "").strip()[:500],
        "notes": _clean(notes, MAX_NOTES),
        "source": _clean(source, 60),
        "created": ts,
        "updated": ts,
    }
    rows = _read()
    rows.append(event)
    _write(rows)
    return event


def edit(principal: Any, eid: str, *, title: Optional[str] = None,
         start: Any = None, end: Any = None, duration_minutes: Any = None,
         all_day: Optional[bool] = None, location: Optional[str] = None,
         link: Optional[str] = None, notes: Optional[str] = None,
         now: Optional[float] = None) -> dict[str, Any]:
    """Change an event. A field left as ``None`` is unchanged."""
    _owner_only(principal)
    rows = _read()
    index = _find(rows, eid)
    if index < 0:
        raise KeyError(f"no event {eid!r}")
    event = rows[index]
    if title is not None:
        clean = _clean(title, MAX_TEXT)
        if not clean:
            raise ValueError("an event needs a title")
        event["title"] = clean
    if start is not None:
        new_start = _epoch(start, "a start time")
        if end in (None, ""):
            # Keep the old duration unless a new duration was asked for.
            duration = event["end"] - event["start"]
            event["end"] = new_start + duration
        event["start"] = new_start
    if end not in (None, ""):
        event["end"] = _epoch(end, "an end time")
    if duration_minutes not in (None, ""):
        event["end"] = event["start"] + int(float(duration_minutes) * 60)
    if all_day is not None:
        event["all_day"] = bool(all_day)
    if location is not None:
        event["location"] = _clean(location, 120)
    if link is not None:
        event["link"] = str(link or "").strip()[:500]
    if notes is not None:
        event["notes"] = _clean(notes, MAX_NOTES)
    if event["end"] <= event["start"]:
        raise ValueError("an event must end after it starts")
    event["updated"] = _now(now)
    rows[index] = event
    _write(rows)
    return event


def delete(principal: Any, eid: str) -> bool:
    """Remove one event; ``False`` when the id is unknown."""
    _owner_only(principal)
    rows = _read()
    index = _find(rows, eid)
    if index < 0:
        return False
    del rows[index]
    _write(rows)
    return True


def items(*, start: Optional[float] = None, end: Optional[float] = None
          ) -> list[dict[str, Any]]:
    """Events overlapping ``[start, end)``, earliest first."""
    rows = sorted(_read(), key=lambda e: (int(e.get("start") or 0), str(e.get("title"))))
    if start is not None:
        rows = [e for e in rows if int(e.get("end") or 0) > float(start)]
    if end is not None:
        rows = [e for e in rows if int(e.get("start") or 0) < float(end)]
    return rows


def day_bounds(when: float) -> tuple[int, int]:
    """Local midnight before and after ``when``."""
    start = datetime.fromtimestamp(when).replace(hour=0, minute=0, second=0,
                                                 microsecond=0)
    return int(start.timestamp()), int((start + timedelta(days=1)).timestamp())


def day(when: Optional[float] = None) -> list[dict[str, Any]]:
    """Events on the local day containing ``when`` (default now)."""
    start, end = day_bounds(float(when if when is not None else time.time()))
    return items(start=start, end=end)


def agenda(start: float, end: float, *, include_reminders: bool = True,
           include_tasks: bool = True) -> list[dict[str, Any]]:
    """Everything scheduled in ``[start, end)``: events, reminders and tasks."""
    rows: list[dict[str, Any]] = []
    for event in items(start=start, end=end):
        rows.append({
            "kind": "event", "id": event["id"], "title": event["title"],
            "start": event["start"], "end": event["end"],
            "all_day": bool(event.get("all_day")),
            "detail": _clean(event.get("location") or "", 80),
            "notes": event.get("notes") or "", "link": event.get("link") or "",
            "source": event.get("source") or "",
        })
    if include_reminders:
        try:
            from . import reminders as reminder_store

            for reminder in reminder_store.items():
                due = reminder.get("due")
                if reminder.get("done") or due is None:
                    continue
                if start <= float(due) < end:
                    block = _block_minutes(reminder)
                    rows.append({
                        "kind": "reminder", "id": reminder["id"],
                        "title": reminder["text"], "start": int(due),
                        "end": int(due) + block * 60,
                        "all_day": False, "detail": reminder.get("source") or "",
                        "notes": "", "link": "", "source": "",
                        "duration_minutes": block,
                    })
        except Exception:  # noqa: BLE001 - the calendar must render without reminders
            pass
    if include_tasks:
        try:
            from . import tasks as task_store

            goal_titles = {str(g.get("id")): str(g.get("title") or "")
                           for g in task_store.goals()}
            for task in task_store.items(include_done=False):
                due = task.get("due")
                if due is None or not start <= float(due) < end:
                    continue
                block = _block_minutes(task)
                cadence = str(task.get("cadence") or "once")
                goal = goal_titles.get(str(task.get("goal_id") or ""), "")
                notes = str(task.get("notes") or "")
                owner = str(task.get("assignee") or "me")
                # The Home agenda reads like a meeting: cadence · goal · note · owner.
                detail = " · ".join(part for part in (cadence, goal, notes, owner) if part)
                rows.append({
                    "kind": "task", "id": task["id"], "title": task["title"],
                    "start": int(due), "end": int(due) + block * 60, "all_day": False,
                    "detail": detail,
                    "notes": notes, "link": "",
                    "source": cadence,
                    "duration_minutes": block,
                })
        except Exception:  # noqa: BLE001 - the calendar must render without tasks
            pass
    order = {"event": 0, "reminder": 1, "task": 2}
    rows.sort(key=lambda r: (int(r.get("start") or 0), order.get(r.get("kind"), 9),
                             str(r.get("title") or "").lower()))
    return rows


def today(now: Optional[float] = None) -> list[dict[str, Any]]:
    """Today's agenda (events, due reminders, open tasks due today)."""
    start, end = day_bounds(float(now if now is not None else time.time()))
    return agenda(start, end)


def upcoming(days: int = 7, now: Optional[float] = None) -> list[dict[str, Any]]:
    """The agenda from now through ``days`` days ahead."""
    ts = float(now if now is not None else time.time())
    return agenda(ts, ts + max(1, int(days)) * DAY)


def summary(now: Optional[float] = None) -> dict[str, int]:
    """Counts for the widget badge."""
    rows = today(now)
    return {
        "today": len(rows),
        "events": sum(1 for r in rows if r["kind"] == "event"),
        "reminders": sum(1 for r in rows if r["kind"] == "reminder"),
        "tasks": sum(1 for r in rows if r["kind"] == "task"),
    }