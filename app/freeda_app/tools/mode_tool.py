"""Tool that lets Freeda switch her own operating mode.

The tool only flips the mode (context.py + the orb toggles); the new toolset is
picked up on the *next* turn, because the running turn already froze its tool
list.

The switch is device independent: it lands on whichever face the prompt came
from (see ``surface.py``), so a switch on the phone moves the phone's mode and
its mode selector, never the Mac's. On the Mac the workspace and orb UIs are
updated through ``assistant``.
"""
from __future__ import annotations

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.runtime import context as ctx
from freeda_app.shared import surface


class SwitchModeTool(BaseTool):
    name = "switch_mode"
    description = (
        "Switch your own operating mode when a request needs a capability you do "
        "not have right now, or when the conversation shifts. The switch applies "
        "to the device you are talking on (the phone's mode is not the Mac's); "
        "the surface note in your prompt says where that is. Modes:\n"
        "- 'chat': memory and identity only (fastest, default).\n"
        "- 'plan': read-only file access, web search, memory.\n"
        "- 'work': full toolset (write files, Jira, email, Exa).\n"
        "- 'terminal': the Freeda terminal's own mode on the Mac: full shell and "
        "file tools, with no approval prompt.\n"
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
                "enum": list(ctx.VISIBLE_MODES),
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
                f"Invalid mode {new_mode!r}. Choose from: {', '.join(ctx.VISIBLE_MODES)}",
                is_error=True,
            )

        here = surface.active()
        current = here.mode()
        if here.face == "mini":
            return ToolResult.text("Freeda Mini is always in 'chat' mode. "
                                   "Switch to the full orb to use another mode.",
                                   is_error=True)
        if new_mode == current:
            return ToolResult.text(f"Already in '{new_mode}' mode on {here.label}.")

        try:
            here.set_mode(new_mode)
        except Exception as exc:
            return ToolResult.text(
                f"Failed to switch to '{new_mode}': {type(exc).__name__}: {exc}",
                is_error=True,
            )

        msg = f"Switched {here.label} from '{current}' to '{new_mode}' mode"
        if reason:
            msg += f" ({reason})"
        msg += ". The new toolset applies from your next turn."
        return ToolResult.text(msg)
