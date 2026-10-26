"""Mode logic for Freeda, shared by the TUI, the orb, and the agent loop.

Four modes (`pyclaw-use mode <m>` or the orb buttons):

    chat  - Qwen, memory read tools only. Identity injected.
    plan  - Qwen, read-only tools + working memory + recall. Identity injected.
    work  - Qwen, full toolset.
    code  - OpenCode. Freeda gets no tools.

This module owns:
  * MODE_TOOL_NAMES        - which tool names each mode may use (None = all)
  * MODE_LABELS            - human labels for the orb
  * VALID_MODES / DEFAULT  - validation
  * current_mode()         - read mode from freeda_modes.json, then pyclaw.json
  * set_mode()             - write mode to pyclaw.json
  * label_for_mode()       - the orb's label string
  * route_name()           - legacy brain/work -> mode name (for the orb)
  * tools_for_mode()       - filter a discovered tool list by mode

Nothing here imports agent.py at module load.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, List, Optional

MODE_TOOL_NAMES: dict[str, Optional[list[str]]] = {
    "chat": [
        "identity_get", "contacts_search", "contacts_get","memory_search","memory_add"
    ],
    "plan": [
        "identity_get", "contacts_search", "contacts_get",
        "read", "ls", "grep", "find",
        "working_memory_add", "working_memory_clear", "working_memory_get",
        "memory_search", "memory_add",
    ],
    "work": None,   # all tools that survived FREEDA_ALLOW / EXCLUDE / ONLY
    "code": [],     # OpenCode handles its own tools
}

MODE_LABELS = {
    "chat": "Qwen · chat",
    "plan": "Qwen · plan (read-only)",
    "work": "Qwen · work (full tools)",
    "code": "OpenCode · code mode",
}

DEFAULT_MODE = "chat"
VALID_MODES = tuple(MODE_TOOL_NAMES.keys())

_TOGGLE_TO_MODE = {
    (False, False, False): {"chat"},
    (True,  False, False): {"chat", "plan"},
    (False, True,  False): {"chat", "work"},
    (True,  True,  False): {"chat", "plan", "work"},
    # Code overrides everything
    (False, False, True):  {"chat", "code"},
    (True,  False, True):  {"chat", "plan", "code"},
    (False, True,  True):  {"chat", "work", "code"},
    (True,  True,  True):  {"chat", "plan", "work", "code"},
}


def active_modes_from_toggles(brain: bool, work: bool, code: bool) -> set[str]:
    return _TOGGLE_TO_MODE[(bool(brain), bool(work), bool(code))]


def combined_tools(modes: set[str]) -> Optional[list[str]]:
    """Union of tool names across active modes. None = all tools, [] = no tools."""
    if "code" in modes:
        return []  # OpenCode handles its own
    if "work" in modes:
        return None  # all tools
    allowed: set[str] = set()
    for m in modes:
        tools = MODE_TOOL_NAMES.get(m)
        if tools is None:
            return None
        allowed.update(tools)
    return sorted(allowed)


def needs_memory(modes: set[str]) -> bool:
    return bool(modes & {"plan", "work", "code"})


def needs_tools(modes: set[str]) -> bool:
    return bool(modes & {"plan", "work"})


def label_for_modes(modes: set[str]) -> str:
    if "code" in modes:
        return "OpenCode · code mode"
    names = sorted(modes - {"chat"})
    if not names:
        return MODE_LABELS["chat"]
    return " + ".join(MODE_LABELS[m] for m in names)


def route_name(brain: bool, work: bool) -> str:
    """Legacy helper: maps orb toggles to a single mode name (most powerful)."""
    modes = active_modes_from_toggles(brain, work, False)
    if "work" in modes:
        return "work"
    if "plan" in modes:
        return "plan"
    return "chat"


def _clean_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in MODE_TOOL_NAMES else DEFAULT_MODE


def _modes_path() -> Path:
    return Path.home() / ".pyclaw" / "freeda_modes.json"


def _pyclaw_path() -> Path:
    return Path.home() / ".pyclaw" / "pyclaw.json"


def current_mode() -> str:
    """Mode from pyclaw.json (user-facing), then freeda_modes.json (orb scratch)."""
    try:
        cfg = json.loads(_pyclaw_path().read_text())
        mode = _clean_mode(cfg.get("agents", {}).get("defaults", {}).get("mode"))
        if mode != DEFAULT_MODE or cfg.get("agents", {}).get("defaults", {}).get("mode"):
            return mode
    except (OSError, ValueError):
        pass

    try:
        runtime = json.loads(_modes_path().read_text())
        if runtime.get("mode"):
            return _clean_mode(runtime["mode"])
    except (OSError, ValueError):
        pass
    return DEFAULT_MODE

def set_mode(mode: str) -> str:
    """Write mode to pyclaw.json and return it. Raises on unknown mode."""
    mode = (mode or "").strip().lower()
    if mode not in VALID_MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {VALID_MODES}")
    path = _pyclaw_path()
    try:
        cfg = json.loads(path.read_text())
    except (OSError, ValueError):
        cfg = {}
    cfg.setdefault("agents", {}).setdefault("defaults", {})["mode"] = mode
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    return mode


def label_for_mode(mode: str) -> str:
    return MODE_LABELS.get(mode, MODE_LABELS[DEFAULT_MODE])


def route_name(brain: bool, work: bool) -> str:
    """Legacy helper: the orb's two toggles map to a mode name."""
    return _TOGGLE_TO_MODE[(bool(brain), bool(work))]


def tools_for_mode(mode: str, tools: List[Any]) -> List[Any]:
    """Filter a discovered tool list by mode. `None` = allow all."""
    allowed = MODE_TOOL_NAMES.get(mode)
    if allowed is None:
        return list(tools)
    allowed_set = set(allowed)
    return [t for t in tools if getattr(t, "name", "") in allowed_set]