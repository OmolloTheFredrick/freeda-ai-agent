"""Phase C1: code-mode backends behind one interface.

See :mod:`.base` for the contract. ``adapter_for`` maps the selected backend
name to its adapter; ``code_native`` reads the ``FREEDA_CODE_NATIVE`` flag, which
C1 defines and reads but does not branch on.
"""
from __future__ import annotations

import os
from typing import Any

from .base import (EVENT_KINDS, MUTATION_MARKERS, PERMISSION_TOOL, Capabilities,
                   CodeResult, CodeTask, CodingAgent, any_mutation,
                   codex_approval_policy, codex_sandbox, grant_allows,
                   grant_can_shell, grant_can_write, permission_tool, stamp_events,
                   status_extra, tool_mutates)

#: The backend names ``code_backend.backend()`` can return.
BACKENDS: tuple[str, ...] = ("opencode", "codex", "copilot")

__all__ = [
    "BACKENDS", "EVENT_KINDS", "MUTATION_MARKERS", "PERMISSION_TOOL", "Capabilities",
    "CodeResult", "CodeTask", "CodingAgent", "adapter_for", "any_mutation",
    "code_native", "codex_approval_policy", "codex_sandbox", "grant_allows",
    "grant_can_shell", "grant_can_write", "permission_tool", "stamp_events",
    "status_extra", "tool_mutates",
]


def code_native() -> bool:
    """Whether native code mode is asked for (``FREEDA_CODE_NATIVE``).

    Off by default. **Phase C1 only reads this**: the flag exists so later steps
    can gate the native path, and nothing in C1 branches on it yet.
    """
    value = str(os.environ.get("FREEDA_CODE_NATIVE", "0")).strip().lower()
    return value not in ("", "0", "false", "no", "off")


def adapter_for(name: str, host: Any) -> CodingAgent:
    """The adapter for a backend name, or the OpenCode one as the default.

    ``host`` is the ``LocalLMClient`` that owns the per-turn state; the adapter
    is stateless apart from that reference, so building one per turn is cheap.
    """
    key = str(name or "").strip().lower()
    if key == "codex":
        from .codex import CodexAgent

        return CodexAgent(host)
    if key == "copilot":
        from .copilot import CopilotAgent

        return CopilotAgent(host)
    from .opencode import OpenCodeAgent

    return OpenCodeAgent(host)
