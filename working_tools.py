"""M0 tool adapters for per-session working memory.

The logic lives in :mod:`freeda_core.working`; these are thin adapters. The new
surface is ``working_add`` / ``working_get`` / ``working_update`` /
``working_done`` / ``working_clear``. The legacy ``working_memory_*`` tools are
kept as logged aliases for one release: ``working_memory_add`` maps a single
line to ``working_add(section='Findings', ...)``.

Every call resolves the principal through ``access`` and fails closed; the file
is per ``(principal, session)`` so one session never inherits another's notes.
"""
from __future__ import annotations

from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, working

# Re-exported so ``agent.py`` can keep importing it from one place.
from freeda_core.working import begin_session, session as current_session  # noqa: F401


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _log_legacy(name: str, detail: str = "") -> None:
    suffix = f": {detail}" if detail else ""
    print(f"[freeda] legacy tool {name} used{suffix}", flush=True)


class WorkingAddTool(BaseTool):
    name = "working_add"
    description = (
        "Add one entry to this session's working notebook. Pick the section that "
        "fits: Goal, Decisions, Constraints, Open items, Findings or Refs. "
        "Decisions and Constraints are pinned (kept through compaction) unless "
        "you pass pin=false. Arguments: section, text, pin (optional bool)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "section": {"type": "string",
                        "enum": list(working.SECTIONS)},
            "text": {"type": "string"},
            "pin": {"type": "boolean"},
        },
        "required": ["section", "text"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        section = str(args.get("section") or "Findings")
        text = str(args.get("text") or "").strip()
        if not text:
            return ToolResult.text("text is required", is_error=True)
        pin = args.get("pin")
        entry = working.add(_principal().id, working.session(), section, text,
                            pin=pin if isinstance(pin, bool) else None)
        return ToolResult.text(
            f"added [{entry['id']}] to {entry['section']}: {entry['text']}")


class WorkingGetTool(BaseTool):
    name = "working_get"
    description = (
        "Return this session's working notebook, or one section of it. Call "
        "this when resuming a task or when the owner asks where things stand. "
        "Arguments: section (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {"section": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        section = str(args.get("section") or "").strip() or None
        return ToolResult.text(working.get_text(_principal().id,
                                                working.session(), section))


class WorkingUpdateTool(BaseTool):
    name = "working_update"
    description = (
        "Edit or close one working entry by id: change its text, set a status "
        "(for example 'done' or 'superseded'), or change its pinned state. "
        "Arguments: id, text (optional), status (optional), pin (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "text": {"type": "string"},
            "status": {"type": "string"},
            "pin": {"type": "boolean"},
        },
        "required": ["id"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        entry_id = str(args.get("id") or "").strip()
        if not entry_id:
            return ToolResult.text("id is required", is_error=True)
        fields: dict[str, Any] = {}
        if args.get("text") is not None:
            fields["text"] = str(args["text"])
        if args.get("status") is not None:
            fields["status"] = str(args["status"])
        if isinstance(args.get("pin"), bool):
            fields["pin"] = args["pin"]
        entry = working.update(_principal().id, working.session(), entry_id, **fields)
        if entry is None:
            return ToolResult.text(f"no entry with id {entry_id}", is_error=True)
        return ToolResult.text(f"updated [{entry['id']}]: {entry['text']}")


class WorkingDoneTool(BaseTool):
    name = "working_done"
    description = (
        "Close the current task: return a short summary of the notebook, "
        "archive the file under working/archive and clear it. Long-term "
        "promotion is a later phase; this only closes the working notebook. "
        "Arguments: summary (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {"summary": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        session = working.session()
        wf = working.load(principal, session)
        status = wf.status()
        if wf.is_empty():
            return ToolResult.text("working memory is already empty")
        note = str(args.get("summary") or "").strip()
        archived = working.archive(principal, session)
        lines = ["Task closed."]
        if note:
            lines.append(note)
        lines.append(status)
        if archived is not None:
            lines.append(f"archived to {archived}")
        return ToolResult.text("\n".join(lines))


class WorkingClearTool(BaseTool):
    name = "working_clear"
    description = (
        "Clear this session's working notebook without archiving. Use at the "
        "end of a task once nothing else is needed."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        working.clear(_principal().id, working.session())
        return ToolResult.text("working memory cleared")


# --------------------------------------------------------------------------- legacy aliases

class WorkingMemoryAddTool(BaseTool):
    name = "working_memory_add"
    description = (
        "Deprecated alias of working_add: append one line to the working "
        "notebook. Recorded under Findings. Arguments: line."
    )
    parameters = {
        "type": "object",
        "properties": {"line": {"type": "string"}},
        "required": ["line"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        line = str(args.get("line") or "").strip()
        if not line:
            return ToolResult.text("line is required", is_error=True)
        _log_legacy("working_memory_add", "maps to working_add/Findings")
        entry = working.add(_principal().id, working.session(), "Findings", line,
                            source="legacy")
        return ToolResult.text(f"appended: {entry['text']}")


class WorkingMemoryGetTool(BaseTool):
    name = "working_memory_get"
    description = (
        "Deprecated alias of working_get: return this session's working notebook."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        _log_legacy("working_memory_get")
        return ToolResult.text(working.get_text(_principal().id, working.session()))


class WorkingMemoryClearTool(BaseTool):
    name = "working_memory_clear"
    description = (
        "Deprecated alias of working_clear: clear this session's working notebook."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        _log_legacy("working_memory_clear")
        working.clear(_principal().id, working.session())
        return ToolResult.text("working memory cleared")
