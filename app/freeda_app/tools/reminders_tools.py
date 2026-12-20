"""Tool adapter for the owner's reminders (Home-view widget).

The logic lives in :mod:`freeda_core.reminders`; this is a thin adapter. The
owner can add, edit, snooze and complete reminders, each with a due time, which
the improved workspace's Home view renders in its Reminders widget.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access
from freeda_core import reminders as store


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _due_epoch(args: dict) -> Optional[int]:
    """A due time from ``due`` (epoch or ISO 8601) or ``in_minutes`` from now."""
    raw = args.get("due")
    if raw not in (None, ""):
        text = str(raw).strip()
        try:
            return int(float(text))
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"could not read a due time from {raw!r}; use ISO 8601 or epoch") from None
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return int(dt.timestamp())
    minutes = args.get("in_minutes")
    if minutes not in (None, ""):
        return int(time.time()) + int(float(minutes)) * 60
    return None


def _human(epoch: Any) -> str:
    try:
        return datetime.fromtimestamp(int(epoch)).strftime("%a %d %b, %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


class RemindersTool(BaseTool):
    name = "reminders"
    description = (
        "Set, edit, snooze and complete the owner's reminders, which appear on "
        "the Home view's Reminders widget with their due date. Owner only. "
        "Arguments: action (add|edit|delete|done|undo|snooze|list); id; text; "
        "due (ISO 8601, e.g. '2026-12-06T09:00:00', or epoch seconds) or "
        "in_minutes from now; minutes (snooze, default 60); source."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string",
                       "enum": ["add", "edit", "delete", "done", "undo", "snooze", "list"]},
            "id": {"type": "string", "description": "Reminder id (edit/delete/done/undo/snooze)."},
            "text": {"type": "string"},
            "due": {"type": "string", "description": "ISO 8601 date/time, or epoch seconds."},
            "in_minutes": {"type": "number", "description": "Due this many minutes from now."},
            "minutes": {"type": "number", "description": "snooze: push due out by this many minutes."},
            "source": {"type": "string", "description": "Short origin label."},
            "duration_minutes": {"type": "integer", "minimum": 15,
                                 "description": "Calendar block for the reminder (minimum 15 minutes)."},
        },
        "required": ["action"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        try:
            return self._run(action, args)
        except PermissionError as exc:
            return ToolResult.text(str(exc), is_error=True)
        except (ValueError, KeyError) as exc:
            return ToolResult.text(str(exc), is_error=True)

    @staticmethod
    def _run(action: str, args: dict) -> ToolResult:
        principal = _principal()
        if action == "add":
            due = _due_epoch(args)
            if due is None:
                return ToolResult.text("add needs a due time (due= or in_minutes=)", is_error=True)
            item = store.add(principal, str(args.get("text") or ""), due,
                             source=str(args.get("source") or ""),
                             duration_minutes=args.get("duration_minutes"))
            return ToolResult.text(f"Reminder {item['id']} due {_human(item['due'])}: {item['text']}")
        if action == "edit":
            rid = str(args.get("id") or "").strip()
            if not rid:
                return ToolResult.text("edit needs an id", is_error=True)
            item = store.edit(principal, rid, text=args.get("text"), due=_due_epoch(args),
                              duration_minutes=args.get("duration_minutes"))
            return ToolResult.text(f"Updated reminder {item['id']}: {item['text']}")
        if action == "delete":
            rid = str(args.get("id") or "").strip()
            if not rid:
                return ToolResult.text("delete needs an id", is_error=True)
            return ToolResult.text(f"Deleted reminder {rid}" if store.delete(principal, rid)
                                   else f"No reminder {rid!r}")
        if action in ("done", "undo"):
            rid = str(args.get("id") or "").strip()
            if not rid:
                return ToolResult.text(f"{action} needs an id", is_error=True)
            if not store.set_done(principal, rid, action == "done"):
                return ToolResult.text(f"No reminder {rid!r}")
            return ToolResult.text(f"Marked {'done' if action == 'done' else 'not done'} {rid}")
        if action == "snooze":
            rid = str(args.get("id") or "").strip()
            if not rid:
                return ToolResult.text("snooze needs an id", is_error=True)
            raw = args.get("minutes")
            minutes = int(float(raw)) if raw not in (None, "") else store.DEFAULT_SNOOZE_MINUTES
            item = store.snooze(principal, rid, minutes)
            return ToolResult.text(f"Snoozed reminder {item['id']} to {_human(item['due'])}")
        if action in ("list", ""):
            rows = store.items()
            if not rows:
                return ToolResult.text("No reminders.")
            lines = [
                f"- {item['id']} [{'done' if item.get('done') else _human(item.get('due'))}] "
                f"{item['text']}" for item in rows[:60]
            ]
            return ToolResult.text(f"{store.due_count()} due\n" + "\n".join(lines))
        return ToolResult.text(f"Unknown action {action!r}", is_error=True)