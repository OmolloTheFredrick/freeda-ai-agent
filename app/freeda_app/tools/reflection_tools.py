"""Tool adapters for the daily self-reflection.

The logic lives in :mod:`freeda_core.reflection`; these are thin adapters.
``reflection_run`` writes (or regenerates) one day's summary from the day's
real evidence, and ``reflection_get`` reads it back, generating it on demand
when it has not been written yet. A reflection is owner-only.
"""
from __future__ import annotations

from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access
from freeda_core import reflection


def _owner() -> bool:
    """Reflections are private to the owner, whoever is asking."""
    try:
        principal = access.current()
    except access.NoPrincipal:
        principal = access.OWNER_LOCAL
    return str(getattr(principal, "role", "") or "") == "owner"


def _parse(raw: Any) -> tuple[Any, str]:
    text = str(raw or "today")
    try:
        return reflection.parse_day(text), ""
    except ValueError:
        return None, (f"could not read the day {text!r}; use 'today', "
                      "'yesterday', a weekday name, or YYYY-MM-DD")


class ReflectionRunTool(BaseTool):
    name = "reflection_run"
    description = (
        "Write the owner's daily reflection for one day: what was done, "
        "implemented, learned, listened to and watched, and what is still open. "
        "Call this when the owner says they are done for the day (\"wrap up my "
        "day\") or asks to refresh it. Owner only. Arguments: day (optional; "
        "'today' by default, or 'yesterday', a weekday, or YYYY-MM-DD), force "
        "(optional bool; rewrite an already-saved day), folder (optional project "
        "folder to read commits from)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "day": {"type": "string"},
            "force": {"type": "boolean"},
            "folder": {"type": "string"},
        },
        "required": [],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        if not _owner():
            return ToolResult.text("the daily reflection is private to the owner",
                                   is_error=True)
        day, error = _parse(args.get("day"))
        if error:
            return ToolResult.text(error, is_error=True)
        try:
            result = reflection.run(day=day, force=bool(args.get("force")),
                                    folder=str(args.get("folder") or ""))
        except Exception as exc:  # noqa: BLE001 - report, never crash the turn
            return ToolResult.text(f"reflection failed: {type(exc).__name__}: {exc}",
                                   is_error=True)
        if not result.get("ok"):
            return ToolResult.text(str(result.get("reason") or "reflection failed"),
                                   is_error=True)
        verb = "saved" if result.get("created") else "already saved"
        return ToolResult.text(f"{verb} the reflection for {result['date']}\n\n"
                               f"{result.get('text') or ''}")


class ReflectionGetTool(BaseTool):
    name = "reflection_get"
    description = (
        "Read the owner's daily reflection for a day, e.g. when the owner asks "
        "\"what did I do yesterday?\". If that day has not been summarised yet it "
        "is generated now from the archive, git log and play history. Owner only. "
        "Arguments: day (optional; 'today' by default, or 'yesterday', a weekday, "
        "or YYYY-MM-DD)."
    )
    parameters = {
        "type": "object",
        "properties": {"day": {"type": "string"}},
        "required": [],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        if not _owner():
            return ToolResult.text("the daily reflection is private to the owner",
                                   is_error=True)
        day, error = _parse(args.get("day"))
        if error:
            return ToolResult.text(error, is_error=True)
        try:
            result = reflection.get(day=day)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"reflection failed: {type(exc).__name__}: {exc}",
                                   is_error=True)
        text = str(result.get("text") or "")
        if not text:
            return ToolResult.text(str(result.get("reason") or
                                       f"nothing is saved for {day.isoformat()}"))
        return ToolResult.text(text)
