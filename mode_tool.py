"""Tool that lets Freeda switch her own operating mode.

The tool only flips the mode (context.py + the orb toggles); the new toolset is
picked up on the *next* turn, because the running turn already froze its tool
list. The workspace and orb UIs are updated immediately via ``assistant``.
"""
from __future__ import annotations

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import context as ctx


class SwitchModeTool(BaseTool):
    name = "switch_mode"
    description = (
        "Switch your own operating mode when a request needs a capability you do "
        "not have right now, or when the conversation shifts. Modes:\n"
        "- 'chat': memory and identity only (fastest, default).\n"
        "- 'plan': read-only file access, web search, memory.\n"
        "- 'work': full toolset (write files, Jira, email, Exa).\n"
        "- 'code': hand the whole task to the OpenCode CLI.\n"
        "The switch takes effect on your next turn, so after calling this tell "
        "the user to resend (or continue) the request. "
        "Arguments: mode (string, required), reason (string, optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "mode": {
                "type": "string",
                "enum": list(ctx.VALID_MODES),
                "description": "The mode to switch to.",
            },
            "reason": {
                "type": "string",
                "description": "Why you are switching (e.g. 'user wants to read a file').",
            },
        },
        "required": ["mode"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        new_mode = str(args.get("mode", "")).strip().lower()
        reason = str(args.get("reason", "")).strip()

        if new_mode not in ctx.VALID_MODES:
            return ToolResult.text(
                f"Invalid mode {new_mode!r}. Choose from: {', '.join(ctx.VALID_MODES)}",
                is_error=True,
            )

        current = ctx.current_mode()
        if new_mode == current:
            return ToolResult.text(f"Already in '{new_mode}' mode.")

        try:
            _apply_mode(new_mode)
        except Exception as exc:
            return ToolResult.text(
                f"Failed to switch to '{new_mode}': {type(exc).__name__}: {exc}",
                is_error=True,
            )

        msg = f"Switched from '{current}' to '{new_mode}' mode"
        if reason:
            msg += f" ({reason})"
        msg += ". The new toolset applies from your next turn."
        return ToolResult.text(msg)


def _apply_mode(mode: str) -> str:
    """Persist ``mode`` and refresh the UIs. Returns 'assistant' or 'context'.

    ``assistant`` is the in-process UI driver (orb + workspace sinks). When it
    is not available (e.g. the standalone ``freeda-tui``), fall back to writing
    the mode directly.
    """
    toggles = ctx.toggles_for_mode(mode)
    try:
        import assistant

        assistant.set_modes(*toggles)
        assistant.push_modes()
        return "assistant"
    except Exception:
        ctx.set_mode(mode)
        return "context"
