"""Tool that lets Freeda switch her own operating mode.

The tool only flips the mode (context.py + the orb toggles); the new toolset is
picked up on the *next* turn, because the running turn already froze its tool
list.

The switch is device independent: it applies to whichever surface owns the
running turn. A surface (the mobile bridge, the TV, ...) claims its turns with
:func:`mode_surface`, and the switch then lands on that device's own mode and
its own mode selector. With no surface claimed the turn belongs to the desktop,
whose workspace and orb UIs are updated through ``assistant``.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import context as ctx

# The surface that owns the turn on this thread, and the process-wide fallback
# for surfaces that run their turn on a thread they do not control.
_LOCAL = threading.local()
_SURFACE: Optional["Surface"] = None


class Surface:
    """How one device reads and writes its own mode."""

    def __init__(self, name: str, apply_mode: Callable[[str], None],
                 current_mode: Optional[Callable[[], str]] = None):
        self.name = name
        self.apply_mode = apply_mode
        self.current_mode = current_mode


def set_mode_surface(surface: Optional[Surface]) -> None:
    """Make ``surface`` the mode owner for this process (None restores the desktop)."""
    global _SURFACE
    _SURFACE = surface


@contextmanager
def mode_surface(name: str, apply_mode: Callable[[str], None],
                 current_mode: Optional[Callable[[], str]] = None):
    """Claim the turns running inside this block for one device.

    ``apply_mode(mode)`` persists the mode for that device and refreshes its own
    mode selector; ``current_mode()`` reads it back. They are used instead of
    the desktop's toggles, so a switch on the phone never moves the desktop and
    vice versa.
    """
    surface = Surface(name, apply_mode, current_mode)
    previous_local = getattr(_LOCAL, "surface", None)
    previous_global = _SURFACE
    _LOCAL.surface = surface
    set_mode_surface(surface)
    try:
        yield surface
    finally:
        _LOCAL.surface = previous_local
        set_mode_surface(previous_global)


def _active_surface() -> Optional[Surface]:
    return getattr(_LOCAL, "surface", None) or _SURFACE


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

        current = current_mode()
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


def current_mode() -> str:
    """The mode of the device that owns this turn."""
    surface = _active_surface()
    if surface is not None and surface.current_mode is not None:
        try:
            return surface.current_mode()
        except Exception:
            pass
    return ctx.current_mode()


def _apply_mode(mode: str) -> str:
    """Persist ``mode`` and refresh the UIs. Returns the writer that was used.

    A claimed surface (phone, TV, ...) owns its own mode, so the switch stays on
    that device. Otherwise the turn is the desktop's: ``assistant`` is the
    in-process UI driver (orb + workspace sinks), and when it is not available
    (e.g. the standalone ``freeda-tui``) the mode is written directly.
    """
    surface = _active_surface()
    if surface is not None:
        surface.apply_mode(mode)
        return surface.name

    toggles = ctx.toggles_for_mode(mode)
    try:
        import assistant

        assistant.set_modes(*toggles)
        assistant.push_modes()
        return "assistant"
    except Exception:
        ctx.set_mode(mode)
        return "context"
