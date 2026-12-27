"""Tool/mode resolution and prompt-note helpers.
Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _dominant_mode(modes: set[str]) -> str:
    """The mode a turn is keyed on (single source: ``context.winning_mode``).

    Used by the per-mode tool filter, so a P5 mode must be named here too —
    otherwise its allowlist would be silently replaced by chat's.
    """
    from freeda_app.runtime import context as ctx
    return _facade().ctx.winning_mode(modes)


def get_tools(self, modes: Optional[set[str]] = None) -> list:
    fa = _facade()._agent()
    use = set(modes) if modes is not None else set(self._active_modes)
    with self._tools_lock:
        if self._tools is None or self._tools_mode != use:
            if self._discovered is None:
                self._discovered = fa.discover_tools()
            found, modules, skipped = self._discovered
            tools, left_out = fa.select_tools(
                found, modules, mode=self._dominant_mode(use))
            # Apply the combined mode filter (union across toggles).
            combined = _facade().ctx.combined_tools(use)
            if combined is not None:
                combined_set = set(combined)
                filtered = []
                for t in tools:
                    if t.name in combined_set:
                        filtered.append(t)
                    else:
                        left_out.append((t.name, f"mode:{sorted(use)}"))
                tools = filtered
            self._tools, self._tool_report = tools, (left_out, skipped)
            self._tools_mode = use
            self._log(f"[freeda] modes={use} tools={len(tools)}: "
                      f"{[t.name for t in tools]}")
            if left_out:
                self._log("[freeda] left out: "
                          + ", ".join(f"{n} ({m})" for n, m in left_out))
            for what, why in skipped:
                self._log("[freeda] not loaded: " + f"{what} - {why}")
        return list(self._tools)


def tools_for_modes(self, modes: set[str]) -> list:
    """Tools the agent would get for an explicit mode set (no turn needed)."""
    return self.get_tools(modes)


def reload_tools(self) -> list:
    with self._tools_lock:
        self._tools = None
        self._tools_mode = None
        self._discovered = None
    return self.get_tools()


def describe_tools(self, modes: Optional[set[str]] = None) -> list[dict[str, str]]:
    fa = _facade()._agent()
    return [
        {"name": t.name, "description": fa._describe(t, 200)}
        for t in self.get_tools(modes)
    ]


def _text_of(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
        )
    return content if isinstance(content, str) else str(content)


def _turn_modes_now(self) -> set:
    return set(getattr(self, "_turn_modes", None) or self._active_modes or {"chat"})


def _brain_name(self) -> str:
    try:
        return self._route_brain(self._turn_modes_now(), text=self._last_turn_text)
    except Exception:
        return ""


def _surface_note(self) -> str:
    """Where this prompt came from, and what her mode means there."""
    try:
        from freeda_app.shared import surface
        modes = self._turn_modes_now()
        return surface.turn_note(self._dominant_mode(modes), modes)
    except Exception:
        return ""


def _mode_note(self) -> str:
    """The P5 per-mode instruction line (empty for existing modes)."""
    try:
        from freeda_app.runtime import context as ctx
        return _facade().ctx.mode_note(self._turn_modes_now())
    except Exception:  # noqa: BLE001 - a note never breaks a turn
        return ""


def _noted(self, caller_system: Optional[str], label: str, model: str) -> str:
    """``caller_system`` plus the notes naming the model and the device."""
    return ((caller_system or _facade().PLAIN_SYSTEM)
            + _facade()._model_note(label, model, self._brain_name())
            + self._surface_note()
            + self._mode_note())


def _split_messages(cls, messages: list[dict[str, Any]]) -> tuple[str | None, str]:
    system_parts: list[str] = []
    conversation_parts: list[str] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "user")).strip().lower()
        content = cls._text_of(message.get("content", ""))
        if not content.strip():
            continue
        if role == "system":
            system_parts.append(content.strip())
        elif role == "assistant":
            conversation_parts.append(f"Previous assistant response:\n{content.strip()}")
        elif role == "tool":
            conversation_parts.append(f"Tool result:\n{content.strip()}")
        else:
            conversation_parts.append(f"User:\n{content.strip()}")
    system_prompt = "\n\n".join(system_parts).strip() or None
    prompt = "\n\n".join(conversation_parts).strip()
    if not prompt:
        raise _facade().APIError("At least one non-empty user message is required.")
    return system_prompt, prompt


def _last_user(cls, messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if isinstance(message, dict) and str(message.get("role", "user")).lower() == "user":
            text = cls._text_of(message.get("content", "")).strip()
            if text:
                return text
    return ""

