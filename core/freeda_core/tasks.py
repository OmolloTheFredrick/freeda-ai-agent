"""Owner task planner: goals, and the tasks tied to them.

Backing store for the ``task_planner`` tool and the Home view's tasks widget.
Two things live in one file:

- **goals** — a product, project or personal outcome with an optional deadline
  (``kind``, ``due``, ``status``);
- **tasks** — daily, weekly, monthly or one-off items, each assigned to ``me``
  or ``freeda``, optionally tied to a goal, with a due time.

Completing a recurring task advances its due time to the next occurrence and
keeps it open (a daily standup stays daily); completing a one-off closes it.

Stored as one 0600 JSON object at
``<home>/principals/owner/tasks.json``. Standard library only.
"""
from __future__ import annotations

import calendar
import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from . import paths, redact

MAX_ITEMS = 500
MAX_TEXT = 280
MAX_NOTES = 1000
CADENCES = ("once", "daily", "weekly", "monthly")
ASSIGNEES = ("me", "freeda")
GOAL_KINDS = ("product", "project", "personal")
STATUSES = ("open", "done")
TICKET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
#: The shortest calendar block a task may occupy (the Home agenda floors here).
MIN_BLOCK_MINUTES = 15


def _block_minutes(value: Any) -> int:
    """A task's calendar-block minutes, floored at :data:`MIN_BLOCK_MINUTES`."""
    try:
        return max(MIN_BLOCK_MINUTES, int(value))
    except (TypeError, ValueError):
        return MIN_BLOCK_MINUTES


def _ticket(value: Any) -> str:
    text = _clean(value, 64)
    if text and not TICKET_ID.fullmatch(text):
        raise ValueError("ticket must be a short AK5 ticket id")
    return text


def tasks_path() -> Path:
    """The owner's tasks file; overridable so tests never write the real one."""
    override = os.environ.get("FREEDA_TASKS_PATH")
    if override:
        return Path(override).expanduser()
    return paths.principal_root("owner") / "tasks.json"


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
        raise PermissionError("only the owner may manage the task planner")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _read_all() -> dict[str, Any]:
    try:
        data = json.loads(tasks_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "goals": [], "tasks": []}
    if not isinstance(data, dict):
        return {"version": 1, "goals": [], "tasks": []}
    goals = [g for g in data.get("goals", []) if isinstance(g, dict)]
    tasks = [t for t in data.get("tasks", []) if isinstance(t, dict)]
    return {"version": 1, "goals": goals, "tasks": tasks}


def _write_all(data: dict[str, Any]) -> None:
    data = dict(data)
    data["goals"] = data.get("goals", [])[-MAX_ITEMS:]
    data["tasks"] = data.get("tasks", [])[-MAX_ITEMS:]
    paths.write_private(tasks_path(), json.dumps(data, indent=2) + "\n")


def _find(rows: list[dict[str, Any]], rid: Any) -> int:
    target = str(rid or "").strip()
    for index, item in enumerate(rows):
        if str(item.get("id")) == target:
            return index
    return -1


def _epoch(value: Any) -> int:
    """Coerce a due time to epoch seconds; refuse what cannot be read."""
    if value is None or value == "":
        raise ValueError("a due time is required")
    try:
        return int(float(value))
    except (TypeError, ValueError):
        raise ValueError(f"could not read a due time from {value!r}") from None


def _pick(value: Any, allowed: tuple[str, ...], default: str) -> str:
    text = str(value or "").strip().lower() or default
    return text if text in allowed else default


def _now(now: Optional[float]) -> int:
    return int(now if now is not None else time.time())


# ---------------------------------------------------------------------------
# Goals
# ---------------------------------------------------------------------------
def add_goal(principal: Any, title: str, *, kind: str = "project", due: Any = None,
             notes: str = "", now: Optional[float] = None) -> dict[str, Any]:
    """Add a product/project/personal goal with an optional deadline."""
    _owner_only(principal)
    clean = _clean(title, MAX_TEXT)
    if not clean:
        raise ValueError("a goal needs a title")
    ts = _now(now)
    goal = {
        "id": _new_id("g"),
        "title": clean,
        "kind": _pick(kind, GOAL_KINDS, "project"),
        "due": _epoch(due) if due not in (None, "") else None,
        "notes": _clean(notes, MAX_NOTES),
        "status": "active",
        "created": ts,
        "updated": ts,
    }
    data = _read_all()
    data["goals"].append(goal)
    _write_all(data)
    return goal


def edit_goal(principal: Any, gid: str, *, title: Optional[str] = None,
              kind: Any = None, due: Any = None, notes: Optional[str] = None,
              status: Any = None, now: Optional[float] = None) -> dict[str, Any]:
    """Change a goal. A field left as ``None`` is unchanged."""
    _owner_only(principal)
    data = _read_all()
    index = _find(data["goals"], gid)
    if index < 0:
        raise KeyError(f"no goal {gid!r}")
    goal = data["goals"][index]
    if title is not None:
        clean = _clean(title, MAX_TEXT)
        if not clean:
            raise ValueError("a goal needs a title")
        goal["title"] = clean
    if kind is not None:
        goal["kind"] = _pick(kind, GOAL_KINDS, goal.get("kind", "project"))
    if due is not None:
        goal["due"] = None if due == "" else _epoch(due)
    if notes is not None:
        goal["notes"] = _clean(notes, MAX_NOTES)
    if status is not None:
        goal["status"] = _pick(status, ("active", "done"), "active")
    goal["updated"] = _now(now)
    data["goals"][index] = goal
    _write_all(data)
    return goal


def delete_goal(principal: Any, gid: str) -> bool:
    """Remove a goal; its tasks stay and are unlinked. ``False`` if unknown."""
    _owner_only(principal)
    data = _read_all()
    index = _find(data["goals"], gid)
    if index < 0:
        return False
    del data["goals"][index]
    for task in data["tasks"]:
        if str(task.get("goal_id") or "") == str(gid):
            task["goal_id"] = ""
    _write_all(data)
    return True


def resolve_goal(value: Any) -> str:
    """A goal id from an id or an exact (case-insensitive) title; else ``""``."""
    text = str(value or "").strip()
    if not text:
        return ""
    data = _read_all()
    if _find(data["goals"], text) >= 0:
        return text
    low = text.lower()
    for goal in data["goals"]:
        if str(goal.get("title") or "").strip().lower() == low:
            return str(goal["id"])
    return ""


def goals() -> list[dict[str, Any]]:
    """Every goal with its task progress, open ones first, soonest deadline first."""
    data = _read_all()
    out = []
    for goal in data["goals"]:
        linked = [t for t in data["tasks"] if str(t.get("goal_id") or "") == str(goal["id"])]
        done = sum(1 for t in linked if t.get("status") == "done")
        row = dict(goal)
        row["total"] = len(linked)
        row["done"] = done
        row["progress"] = round(done / len(linked), 2) if linked else 0.0
        out.append(row)
    out.sort(key=lambda g: (g.get("status") == "done",
                            float(g.get("due") or float("inf"))))
    return out


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
def add(principal: Any, title: str, *, assignee: str = "me", cadence: str = "once",
        due: Any = None, goal: str = "", project: str = "", priority: str = "normal",
        notes: str = "", ticket: str = "", duration_minutes: Any = None,
        now: Optional[float] = None) -> dict[str, Any]:
    """Add one task. A recurring task may have no due time yet."""
    _owner_only(principal)
    clean = _clean(title, MAX_TEXT)
    if not clean:
        raise ValueError("a task needs a title")
    ts = _now(now)
    task = {
        "id": _new_id("t"),
        "title": clean,
        "notes": _clean(notes, MAX_NOTES),
        "assignee": _pick(assignee, ASSIGNEES, "me"),
        "cadence": _pick(cadence, CADENCES, "once"),
        "priority": _pick(priority, ("low", "normal", "high"), "normal"),
        "status": "open",
        "due": _epoch(due) if due not in (None, "") else None,
        "goal_id": resolve_goal(goal),
        "project": _clean(project, 80),
        "ticket": _ticket(ticket),
        "duration_minutes": _block_minutes(duration_minutes),
        "completions": 0,
        "created": ts,
        "updated": ts,
        "done_at": None,
    }
    data = _read_all()
    data["tasks"].append(task)
    _write_all(data)
    return task


def edit(principal: Any, tid: str, *, title: Optional[str] = None,
         assignee: Any = None, cadence: Any = None, due: Any = None,
         priority: Any = None, project: Optional[str] = None, notes: Optional[str] = None,
         goal: Any = None, ticket: Any = None, duration_minutes: Any = None,
         now: Optional[float] = None) -> dict[str, Any]:
    """Change a task. A field left as ``None`` is unchanged; ``goal=''`` unlinks."""
    _owner_only(principal)
    data = _read_all()
    index = _find(data["tasks"], tid)
    if index < 0:
        raise KeyError(f"no task {tid!r}")
    task = data["tasks"][index]
    if title is not None:
        clean = _clean(title, MAX_TEXT)
        if not clean:
            raise ValueError("a task needs a title")
        task["title"] = clean
    if assignee is not None:
        task["assignee"] = _pick(assignee, ASSIGNEES, task.get("assignee", "me"))
    if cadence is not None:
        task["cadence"] = _pick(cadence, CADENCES, task.get("cadence", "once"))
    if priority is not None:
        task["priority"] = _pick(priority, ("low", "normal", "high"),
                                 task.get("priority", "normal"))
    if due is not None:
        task["due"] = None if due == "" else _epoch(due)
    if project is not None:
        task["project"] = _clean(project, 80)
    if notes is not None:
        task["notes"] = _clean(notes, MAX_NOTES)
    if goal is not None:
        task["goal_id"] = resolve_goal(goal)
    if ticket is not None:
        task["ticket"] = _ticket(ticket)
    if duration_minutes is not None:
        task["duration_minutes"] = _block_minutes(duration_minutes)
    task["updated"] = _now(now)
    data["tasks"][index] = task
    _write_all(data)
    return task


def delete(principal: Any, tid: str) -> bool:
    """Remove one task; ``False`` when the id is unknown."""
    _owner_only(principal)
    data = _read_all()
    index = _find(data["tasks"], tid)
    if index < 0:
        return False
    del data["tasks"][index]
    _write_all(data)
    return True


def assign(principal: Any, tid: str, assignee: str,
           now: Optional[float] = None) -> dict[str, Any]:
    """Move a task between ``me`` and ``freeda``."""
    return edit(principal, tid, assignee=assignee, now=now)


def _step(base: datetime, cadence: str) -> datetime:
    if cadence == "daily":
        return base + timedelta(days=1)
    if cadence == "weekly":
        return base + timedelta(days=7)
    month = base.month + 1
    year = base.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return base.replace(year=year, month=month,
                        day=min(base.day, calendar.monthrange(year, month)[1]))


def _next_due(due: Optional[int], cadence: str, now: int) -> Optional[int]:
    """The first occurrence after ``now``, never one already in the past."""
    if cadence not in ("daily", "weekly", "monthly"):
        return None
    base = datetime.fromtimestamp(due) if due else datetime.fromtimestamp(now)
    for _ in range(400):
        base = _step(base, cadence)
        stamp = int(base.timestamp())
        if stamp > now:
            return stamp
    return int(base.timestamp()) + 86400


def complete(principal: Any, tid: str, *, at: Optional[float] = None,
             rollover: bool = True) -> dict[str, Any]:
    """Complete a task.

    A recurring task advances to its next due and stays open; a one-off closes.
    ``rollover`` on a recurring task can be set false at the call site.
    """
    _owner_only(principal)
    data = _read_all()
    index = _find(data["tasks"], tid)
    if index < 0:
        raise KeyError(f"no task {tid!r}")
    ts = _now(at)
    task = data["tasks"][index]
    cadence = str(task.get("cadence") or "once")
    task["completions"] = int(task.get("completions") or 0) + 1
    task["done_at"] = ts
    task["updated"] = ts
    if rollover and cadence in ("daily", "weekly", "monthly"):
        task["due"] = _next_due(task.get("due"), cadence, ts)
        task["status"] = "open"
    else:
        task["status"] = "done"
    data["tasks"][index] = task
    _write_all(data)
    return task


def reopen(principal: Any, tid: str, now: Optional[float] = None) -> dict[str, Any]:
    """Put a completed task back to open."""
    _owner_only(principal)
    data = _read_all()
    index = _find(data["tasks"], tid)
    if index < 0:
        raise KeyError(f"no task {tid!r}")
    task = data["tasks"][index]
    task["status"] = "open"
    task["done_at"] = None
    task["updated"] = _now(now)
    data["tasks"][index] = task
    _write_all(data)
    return task


def _sort_key(task: dict[str, Any]) -> tuple:
    return (task.get("status") == "done",
            task.get("due") is None,
            float(task.get("due") or 0),
            {"high": 0, "normal": 1, "low": 2}.get(str(task.get("priority")), 1),
            str(task.get("title") or "").lower())


def items(*, assignee: str = "", include_done: bool = True,
          goal: str = "") -> list[dict[str, Any]]:
    """Tasks, open first then by due and priority (the Home widget's reader)."""
    rows = [dict(t) for t in _read_all()["tasks"]]
    if assignee:
        rows = [t for t in rows if str(t.get("assignee")) == str(assignee)]
    if goal:
        rows = [t for t in rows if str(t.get("goal_id") or "") == str(goal)]
    if not include_done:
        rows = [t for t in rows if t.get("status") != "done"]
    rows.sort(key=_sort_key)
    return rows


def groups(*, include_done: bool = True) -> dict[str, list[dict[str, Any]]]:
    """The widget's two sections: tasks assigned to Freeda and to the owner."""
    return {name: items(assignee=name, include_done=include_done)
            for name in ASSIGNEES}


def summary(*, now: Optional[float] = None) -> dict[str, int]:
    """Counts for the widget badges and filters."""
    ts = float(now if now is not None else time.time())
    data = _read_all()
    rows = data["tasks"]
    open_rows = [t for t in rows if t.get("status") != "done"]
    return {
        "all": len(rows),
        "open": len(open_rows),
        "freeda": sum(1 for t in open_rows if t.get("assignee") == "freeda"),
        "me": sum(1 for t in open_rows if t.get("assignee") == "me"),
        "overdue": sum(1 for t in open_rows
                       if t.get("due") is not None and float(t["due"]) <= ts),
        "goals": len([g for g in data["goals"] if g.get("status") != "done"]),
    }


def due(*, now: Optional[float] = None) -> list[dict[str, Any]]:
    """Open tasks whose due time has passed — the reminder/scheduler reader."""
    ts = float(now if now is not None else time.time())
    return [dict(t) for t in _read_all()["tasks"]
            if t.get("status") != "done" and t.get("due") is not None
            and float(t["due"]) <= ts]
