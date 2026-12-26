"""Tool adapter for the daily brief (read-only).

The logic lives in :mod:`freeda_core.brief`; this is a thin adapter. The brief is
owner-only, and reading it never writes one — the 08:00 loop writes it, this only
reads it back (mirrors ``reflection_tools``).
"""
from __future__ import annotations

import datetime as _dt
from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, brief


def _owner() -> bool:
    """The brief is private to the owner, whoever is asking."""
    try:
        principal = access.current()
    except access.NoPrincipal:
        principal = access.OWNER_LOCAL
    return str(getattr(principal, "role", "") or "") == "owner"


def _resolve_day(raw: Any) -> str:
    text = str(raw or "today").strip().lower()
    if text in ("", "today"):
        return brief.local_day()
    if text == "yesterday":
        return (brief.local_date() - _dt.timedelta(days=1)).isoformat()
    return text


class BriefGetTool(BaseTool):
    name = "brief"
    description = (
        "Read the owner's daily brief for a day: approvals waiting, priority inbox "
        "threads, today's calendar, career discovery and yesterday's reflection. "
        "Owner only. Arguments: day (optional; 'today' by default, or 'yesterday', "
        "or YYYY-MM-DD)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "day": {"type": "string",
                    "description": "'today' (default), 'yesterday', or YYYY-MM-DD."},
        },
        "required": [],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        if not _owner():
            return ToolResult.text("the daily brief is private to the owner",
                                   is_error=True)
        day = _resolve_day(args.get("day"))
        saved = brief.read(day=day)
        if not saved:
            return ToolResult.text(f"No brief saved for {day}.")
        return ToolResult.text(str(saved.get("text") or ""))
