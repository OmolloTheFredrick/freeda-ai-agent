"""Tool adapter for the owner's notifications (Home-view widget).

The logic lives in :mod:`freeda_core.notifications`; this is a thin adapter. The
owner can set, edit and delete notifications, which the improved workspace's
Home view renders in its Notifications widget.
"""
from __future__ import annotations

from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access
from freeda_core import notifications as store


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


class NotificationsTool(BaseTool):
    name = "notifications"
    description = (
        "Set, edit and delete the owner's notifications, which appear on the Home "
        "view's Notifications widget. Owner only. Arguments: action "
        "(add|edit|delete|mark_read|clear|list); id (edit/delete/mark_read); title; "
        "body; level (info|success|warning|critical); source (short origin label); "
        "unread_only (list)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string",
                       "enum": ["add", "edit", "delete", "mark_read", "clear", "list"]},
            "id": {"type": "string", "description": "Notification id (edit/delete/mark_read)."},
            "title": {"type": "string"},
            "body": {"type": "string"},
            "level": {"type": "string", "enum": ["info", "success", "warning", "critical"]},
            "source": {"type": "string", "description": "Short origin label, e.g. 'Career', 'Jira'."},
            "unread_only": {"type": "boolean", "description": "list: show only unread."},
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
            item = store.add(principal, str(args.get("title") or ""),
                             str(args.get("body") or ""),
                             level=str(args.get("level") or "info"),
                             source=str(args.get("source") or ""))
            return ToolResult.text(f"Added notification {item['id']}: {item['title']}")
        if action == "edit":
            nid = str(args.get("id") or "").strip()
            if not nid:
                return ToolResult.text("edit needs an id", is_error=True)
            item = store.edit(principal, nid, title=args.get("title"),
                              body=args.get("body"), level=args.get("level"))
            return ToolResult.text(f"Updated notification {item['id']}: {item['title']}")
        if action == "delete":
            nid = str(args.get("id") or "").strip()
            if not nid:
                return ToolResult.text("delete needs an id", is_error=True)
            return ToolResult.text(f"Deleted notification {nid}" if store.delete(principal, nid)
                                   else f"No notification {nid!r}")
        if action == "mark_read":
            nid = str(args.get("id") or "").strip()
            if not nid:
                return ToolResult.text("mark_read needs an id", is_error=True)
            return ToolResult.text(f"Marked read {nid}" if store.mark_read(principal, nid)
                                   else f"No notification {nid!r}")
        if action == "clear":
            return ToolResult.text(f"Cleared {store.clear(principal)} notifications.")
        if action in ("list", ""):
            rows = store.items(unread_only=bool(args.get("unread_only")))
            if not rows:
                return ToolResult.text("No notifications.")
            lines = [
                f"- {item['id']} [{'unread' if item.get('unread') else 'read'}] "
                f"{item['title']}" + (f" — {item['body']}" if item.get("body") else "")
                for item in rows[:40]
            ]
            return ToolResult.text(f"{store.unread_count()} unread\n" + "\n".join(lines))
        return ToolResult.text(f"Unknown action {action!r}", is_error=True)