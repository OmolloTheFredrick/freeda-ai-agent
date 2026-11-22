"""Tool adapters for the owner's shared status line.

The logic lives in :mod:`freeda_core.status`; these are thin adapters. The
surface is ``status_set`` (owner only: set or clear "I'm going to bed") and
``status_get`` (read it). Readers in the roles the owner named — partner and
family by default — also get the line injected into their prompt, so they can
simply ask "what's Fred doing?".
"""
from __future__ import annotations

from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access
from freeda_core import status as status_store


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


class StatusSetTool(BaseTool):
    name = "status_set"
    description = (
        "Set or clear the owner's shared status line that partner and family may "
        "see, e.g. 'going to bed', 'at work until 6', 'flying, offline'. Only the "
        "owner may use this. Pass text='' to clear it now. Arguments: text, "
        "ttl_minutes (optional; default 720, 0 = no expiry), visible_to (optional "
        "list of roles; default ['partner','family'])."
    )
    parameters = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "ttl_minutes": {"type": "integer"},
            "visible_to": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["text"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        text = str(args.get("text") or "").strip()
        raw_ttl = args.get("ttl_minutes")
        try:
            ttl = int(raw_ttl) if raw_ttl is not None else status_store.DEFAULT_TTL_MINUTES
        except (TypeError, ValueError):
            return ToolResult.text("ttl_minutes must be a whole number", is_error=True)
        visible = args.get("visible_to")
        if visible is not None and not isinstance(visible, list):
            return ToolResult.text("visible_to must be a list of roles", is_error=True)
        try:
            item = status_store.set_status(
                _principal(), text, ttl_minutes=ttl,
                visible_to=visible if isinstance(visible, list) else None)
        except PermissionError as exc:
            return ToolResult.text(str(exc), is_error=True)
        if not item:
            return ToolResult.text("status cleared")
        roles = ", ".join(item.get("visible_to") or [])
        return ToolResult.text(f"status set: {item['text']} (visible to {roles})")


class StatusGetTool(BaseTool):
    name = "status_get"
    description = (
        "Read the owner's shared status line, e.g. when someone asks 'what is "
        "Fred doing?'. Returns 'no status is set' when there is none or it has "
        "expired."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        return ToolResult.text(status_store.summary(_principal().role))