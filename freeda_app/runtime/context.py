"""Mode logic for Freeda, shared by the TUI, the orb, and the agent loop.

Five modes (`pyclaw-use mode <m>`, the orb buttons, or the terminal's `mode`):

    chat     - Qwen, memory read tools only. Identity injected.
    plan     - Qwen, read-only tools + working memory + recall. Identity injected.
    work     - Qwen, full toolset.
    terminal - the Freeda terminal's own agent loop: full shell + file tools.
    code     - OpenCode, Copilot or Codex (the selected code backend). Freeda gets no tools.

``terminal`` is a device mode (the terminal keeps its own mode, like the phone),
so it is not part of the orb's legacy brain/work/code toggles.

This module owns:
  * MODE_TOOL_NAMES        - which tool names each mode may use (None = all)
  * MODE_TIERS             - which brain/tier serves each mode's turns
  * MODE_ESCALATE          - the stronger tier a mode escalates to on failure
  * BUDGET                 - per-turn cost cap and USD/1k-token price table
  * MODE_LABELS            - human labels for the orb
  * VALID_MODES / DEFAULT  - validation
  * current_mode()         - read mode from freeda_modes.json, then pyclaw.json
  * set_mode()             - write mode to pyclaw.json
  * label_for_mode()       - the orb's label string
  * route_name()           - legacy brain/work -> mode name (for the orb)
  * tools_for_mode()       - filter a discovered tool list by mode
  * reload_tool_config()   - (re)read freeda_tools.json; edits apply live

Tool membership is editable in ``freeda_tools.json`` (repo default) with an
optional ``~/.freeda/tools.json`` override or ``FREEDA_TOOLS_CONFIG`` path.
``reload_tool_config()`` mutates ``MODE_TOOL_NAMES`` in place so a long-running
process picks up edits without a restart; a broken file keeps the last good
config.

Nothing here imports agent.py at module load.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, List, Optional

from freeda_app.runtime import prompts

DEFAULT_MODE_TOOL_NAMES: dict[str, Optional[list[str]]] = {
    "chat": [
        "identity_get", "identity_add",
        "master_get", "master_set", "self_get", "self_set",
        "relationship_get", "relationship_set", "contacts_set",
        "skill_read", "skill_add", "skill_used", "skill_suggest", "skill_stats",
        "list_all_tools", "list_all_skills",
        "contacts_search", "contacts_get", "exa_search", "exa_fetch",
        "memory_search", "memory_add",
        "remember", "recall", "memory_update", "memory_inspect", "forget",
        "memory_inbox_list", "memory_inbox_resolve",
        "memory_snapshot", "project_chronicle",
        "working_add", "working_get", "working_update", "working_done",
        "working_clear", "context_pin", "context_status",
        "working_memory_add", "working_memory_clear", "working_memory_get",
        "session_search", "session_recall", "session_read", "session_list",
        "compact_now",
        "recent_updates",
        "app",
        "system_diagnostics",
        "status_set", "status_get",
        "notifications",
        "reminders",
        "task_planner",
        "brief",
        "calendar",
        "career_jobs",
        "career_briefing",
    ],
    "plan": [
        "identity_get", "identity_add",
        "master_get", "master_set", "self_get", "self_set",
        "relationship_get", "relationship_set", "contacts_set",
        "skill_read", "skill_add", "skill_used", "skill_suggest", "skill_stats",
        "list_all_tools", "list_all_skills",
        "contacts_search", "contacts_get",
        "read", "ls", "grep", "find",
        "working_add", "working_get", "working_update", "working_done",
        "working_clear", "context_pin", "context_status",
        "working_memory_add", "working_memory_clear", "working_memory_get",
        "memory_search", "memory_add",
        "remember", "recall", "memory_update", "memory_inspect", "forget",
        "memory_inbox_list", "memory_inbox_resolve",
        "memory_snapshot", "project_chronicle",
        "session_search", "session_recall", "session_read", "session_list",
        "compact_now",
        "notifications",
        "reminders",
        "task_planner",
        "brief",
        "calendar",
        "system_diagnostics",
    ],
    "work": None,   # all tools that survived FREEDA_ALLOW / EXCLUDE / ONLY
    # P5 modes. ``research`` and ``review`` are read-only: their allowlists
    # contain no side-effect tool, and ``freeda_core.policy`` enforces the same
    # rule even if a config adds one back. ``guest`` is chat-only with no tools
    # or memory; ``ambient`` is a hidden, tool-less background mode. ``voice``
    # is assigned chat's list below.
    "research": [
        "switch_mode",
        "simple_web_search", "exa_search", "exa_fetch", "exa_agent",
        "memory_search", "memory_inspect", "recall",
        "memory_snapshot", "project_chronicle",
        "session_search", "session_recall", "session_read", "session_list",
        "read", "ls", "grep", "find",
        "list_all_tools", "list_all_skills",
        "context_status", "status_get",
    ],
    "review": [
        "switch_mode",
        "read", "ls", "grep", "find",
        "memory_search", "memory_inspect", "recall",
        "memory_snapshot", "project_chronicle",
        "session_search", "session_recall", "session_read", "session_list",
        "context_status", "status_get",
    ],
    "guest": [],
    "ambient": [],
    "terminal": None,  # the terminal's own agent loop: full shell + file tools
    "code": [],     # the code backend (OpenCode/Copilot/Codex) handles its own tools
}

# Voice is chat with the fast tier and a short-answer note: the same read-only
# memory/identity surface, assigned after the literal so it stays in step.
DEFAULT_MODE_TOOL_NAMES["voice"] = list(DEFAULT_MODE_TOOL_NAMES["chat"])

# Modes that own the whole turn: when one is active, the other modes' tools do
# not widen its allowlist. The bridge always adds "chat" to the active set, so
# without this a read-only or guest turn would inherit chat's write tools.
EXCLUSIVE_MODES: tuple[str, ...] = ("guest", "review", "research", "ambient")

# Read-only modes: no side-effect tool may run in these, ever (stricter than
# the plan's "no side effect after a fetch" and much easier to reason about).
READ_ONLY_MODES: frozenset[str] = frozenset({"research", "review"})

# Hidden modes are accepted internally (config, CLI) but never offered by the
# user-facing switchers.
DEFAULT_HIDDEN_MODES: frozenset[str] = frozenset({"ambient"})
# Live value: rebound by reload_tool_config() from freeda.modes.json.
HIDDEN_MODES: frozenset[str] = DEFAULT_HIDDEN_MODES

# Mutated in place by reload_tool_config(): agent.py imports this dict object,
# so rebinding the name would leave the agent on stale data.
MODE_TOOL_NAMES: dict[str, Optional[list[str]]] = {
    mode: (list(names) if isinstance(names, list) else names)
    for mode, names in DEFAULT_MODE_TOOL_NAMES.items()
}


def code_native() -> bool:
    """Whether native code mode is asked for (``FREEDA_CODE_NATIVE``)."""
    from freeda_core.coding_agents import code_native as _native

    return _native()


# The native code toolset (Phase C2, §22). With ``FREEDA_CODE_NATIVE=1`` a code
# turn runs on PyClaw's own loop, so Freeda's model needs the jailed direct
# tools, the ``code_task`` family, and the memory/recall/skills/working surface.
# With the flag off ``combined_tools`` still returns ``[]`` (byte-identical to
# C1), and this list is never consulted.
NATIVE_CODE_TOOLS: tuple[str, ...] = (
    "switch_mode",
    # direct, jailed project tools
    "code_read", "code_search", "code_diff", "git_status", "code_patch",
    # the code-task family (sub-agent hand-off)
    "code_task", "code_status", "code_cancel",
    # memory + recall
    "memory_search", "memory_add", "remember", "recall", "memory_update",
    "memory_inspect", "forget", "memory_inbox_list", "memory_inbox_resolve",
    "memory_snapshot", "project_chronicle",
    "session_search", "session_recall", "session_read", "session_list",
    "compact_now",
    # skills + working memory
    "skill_read", "skill_add", "skill_used", "skill_suggest", "skill_stats",
    "working_add", "working_get", "working_update", "working_done",
    "working_clear", "context_pin", "context_status",
    "working_memory_add", "working_memory_clear", "working_memory_get",
    "list_all_tools", "list_all_skills",
)

# Per-tool display metadata (cmd/desc/source) and per-mode UI hints.
TOOL_META: dict[str, dict[str, Any]] = {}
UI_META: dict[str, dict[str, Any]] = {}

DEFAULT_MODE_LABELS = {
    "chat": "Chat Mode",
    "plan": "Brain Mode",
    "work": "Work Mode",
    "terminal": "Terminal Mode",
    "code": "Code Mode",
    "research": "Research Mode",
    "review": "Review Mode",
    "ambient": "Ambient",
    "voice": "Voice Mode",
    "guest": "Guest Mode",
}
# Mode labels, mutated in place by reload_tool_config() (freeda.modes.json).
MODE_LABELS: dict[str, str] = dict(DEFAULT_MODE_LABELS)

# The model (brain/tier) names declared by freeda.modes.json, for the UI. The
# chains themselves live in freeda.config.json / ~/.freeda/config.json.
MODELS: list[str] = []

# The default mode. Live value: rebound by reload_tool_config().
BUILTIN_DEFAULT_MODE = "chat"
DEFAULT_MODE = BUILTIN_DEFAULT_MODE
VALID_MODES = tuple(MODE_TOOL_NAMES.keys())
# Modes a user-facing switcher may offer (hidden modes stay valid internally).
# Rebound by reload_tool_config() when the config lists hidden modes.
VISIBLE_MODES = tuple(m for m in VALID_MODES if m not in HIDDEN_MODES)

# Which brain serves each mode's turns. Editable in ``freeda_tools.json`` under
# ``tiers`` — a mode maps to a brain name, or to ``{"tier": ..., "escalate_to":
# ...}`` for a future per-turn router. Defaults reproduce the historical
# mapping (chat -> base, plan/work -> think, terminal -> terminal, code ->
# code), so a config that says nothing changes nothing. A value naming a tier
# (main/deep/fast/utility/vision) resolves through ``brains.py``, where a tier
# inherits a core chain until it is given its own.
DEFAULT_MODE_TIERS: dict[str, str] = {
    "chat": "base",
    "plan": "think",
    "work": "think",
    "terminal": "terminal",
    "code": "code",
    # P5 modes: research wants a strong reader, review the deep tier, voice the
    # fast tier, ambient the cheapest background tier, guest plain chat.
    "research": "main",
    "review": "deep",
    "voice": "fast",
    "ambient": "utility",
    "guest": "base",
}
MODE_TIERS: dict[str, str] = dict(DEFAULT_MODE_TIERS)

# Per-turn escalation: a mode may name a stronger tier for ``router.py`` to
# reach for when a turn is going badly (repeated tool failures). Empty by
# default, so a config that says nothing never escalates — today's behavior.
DEFAULT_MODE_ESCALATE: dict[str, str] = {}
MODE_ESCALATE: dict[str, str] = {}

# Router knobs, editable in ``freeda_tools.json`` under ``router``:
#   escalate_after     - consecutive failed turns before escalating
#   downgrade_trivial  - route a plainly trivial prompt to the ``fast`` tier
DEFAULT_ROUTER: dict[str, Any] = {"escalate_after": 2, "downgrade_trivial": False}
ROUTER: dict[str, Any] = dict(DEFAULT_ROUTER)

# Per-turn cost cap, editable in ``freeda_tools.json`` under ``budget``:
#   usd    - per-turn budget in USD; 0 (the default) disables the cap
#   prices - USD per 1k tokens, keyed by ``"provider/model"`` or ``"provider"``,
#            each ``{"in": x, "out": y}``. A candidate with no price is "free"
#            for the estimate, so an unpriced chain never trips the cap.
# ``FREEDA_TURN_BUDGET`` in the environment overrides ``usd`` so a one-off run
# can be capped without editing config.
DEFAULT_BUDGET: dict[str, Any] = {"usd": 0.0, "prices": {}}
BUDGET: dict[str, Any] = {"usd": 0.0, "prices": {}}

# Precedence when a turn carries several modes: the strongest wins, exactly as
# the old hardcoded ``brain_for_modes`` ordered them.
# Strongest first. Existing pairs keep their order (code > terminal > work >
# plan > chat); the P5 modes slot in where their scope demands it — guest owns
# the turn, read-only modes outrank work so they cannot inherit write tools.
_MODE_TIER_PRECEDENCE = ("guest", "code", "terminal", "review", "research",
                         "work", "plan", "voice", "ambient", "chat")


# ---------------------------------------------------------------------------
# Editable tool config (freeda_tools.json)
# ---------------------------------------------------------------------------
TOOLS_CONFIG_NAME = "freeda_tools.json"
_CONFIG_CACHE: dict[str, Any] = {"stamp": None, "path": None, "loaded": False,
                                 "warnings": (), "data": {}}


def _config_candidates() -> list[Path]:
    paths: list[Path] = []
    override = os.environ.get("FREEDA_TOOLS_CONFIG")
    if override:
        paths.append(Path(override).expanduser())
    paths.append(Path.home() / ".freeda" / "tools.json")
    paths.append(Path(__file__).resolve().parent.parent / "data" / TOOLS_CONFIG_NAME)
    return paths


def active_tool_config_path() -> Optional[Path]:
    """The first existing config: env override, user file, then repo file."""
    for path in _config_candidates():
        if path.is_file():
            return path
    return None


MODES_CONFIG_NAME = "freeda.modes.json"


def _modes_candidates() -> list[Path]:
    """Where ``freeda.modes.json`` is looked for: env, user file, then repo."""
    paths: list[Path] = []
    override = os.environ.get("FREEDA_MODES_CONFIG")
    if override:
        paths.append(Path(override).expanduser())
    paths.append(Path.home() / ".freeda" / "modes.json")
    paths.append(Path(__file__).resolve().parent.parent / "data" / MODES_CONFIG_NAME)
    return paths


def active_modes_config_path() -> Optional[Path]:
    """The first existing modes config: env override, user file, then repo file."""
    for path in _modes_candidates():
        if path.is_file():
            return path
    return None


def _read_config(path: Optional[Path]) -> tuple[dict[str, Any], bool]:
    """Read a JSON object from ``path``; return ``(data, failed)``."""
    if path is None:
        return {}, False
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            raise ValueError("top level must be an object")
        return data, False
    except (OSError, ValueError):
        return {}, True


def _stamp(path: Optional[Path]) -> Optional[tuple[str, int, int]]:
    if path is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def _defaults() -> dict[str, Optional[list[str]]]:
    return {
        mode: (list(names) if isinstance(names, list) else names)
        for mode, names in DEFAULT_MODE_TOOL_NAMES.items()
    }


def _clean_names(value: Any) -> Optional[list[str]]:
    """De-duplicated tool names. None means '*' / null (all tools)."""
    if value is None or value == "*":
        return None
    if not isinstance(value, list):
        return None
    seen: set[str] = set()
    names: list[str] = []
    for item in value:
        name = str(item or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _normalize_modes(raw: Any) -> tuple[dict[str, Optional[list[str]]], list[str]]:
    warnings: list[str] = []
    modes = _defaults()
    if not isinstance(raw, dict):
        return modes, warnings
    for mode in VALID_MODES:
        if mode not in raw:
            continue  # keep the built-in default for a missing mode
        value = raw[mode]
        if value is None or value == "*":
            modes[mode] = None
        elif isinstance(value, list):
            modes[mode] = _clean_names(value) or []
        else:
            warnings.append(
                f"modes.{mode}: expected a list or '*', got {type(value).__name__}; "
                "using the default"
            )
    extras = set(raw) - set(VALID_MODES)
    if extras:
        warnings.append(f"unknown modes ignored: {', '.join(sorted(extras))}")
    return modes, warnings


def _normalize_modes_config(raw: dict[str, Any]) -> tuple[
        dict[str, Optional[list[str]]], dict[str, str], set[str], str,
        dict[str, str], dict[str, str], dict[str, str], list[str]]:
    """Modes, labels, hidden, default, tiers, escalation and notes.

    ``freeda.modes.json`` may shape each mode as a plain tool list (as the old
    ``freeda_tools.json`` did) or as an object ``{label, tier, escalate_to,
    tools, note}``. Top-level ``tiers``/``labels`` are accepted too, so an older
    config keeps working. Missing modes keep the built-in default.
    """
    warnings: list[str] = []
    modes = _defaults()
    labels = dict(DEFAULT_MODE_LABELS)
    tiers = dict(DEFAULT_MODE_TIERS)
    escalate = dict(DEFAULT_MODE_ESCALATE)
    notes: dict[str, str] = {}

    top_tiers = raw.get("tiers")
    if top_tiers is not None:
        t, e, tw = _normalize_tiers(top_tiers)
        tiers.update(t)
        escalate.update(e)
        warnings.extend(tw)

    labels_raw = raw.get("labels")
    if isinstance(labels_raw, dict):
        for mode, value in labels_raw.items():
            if mode in VALID_MODES and str(value or "").strip():
                labels[mode] = str(value).strip()

    entries = raw.get("modes")
    if entries is not None and not isinstance(entries, dict):
        warnings.append("modes: expected an object")
        entries = None
    for mode, value in (entries or {}).items():
        if mode not in VALID_MODES:
            warnings.append(f"modes.{mode}: unknown mode ignored")
            continue
        if value is None or value == "*":
            modes[mode] = None
            continue
        if isinstance(value, list):
            modes[mode] = _clean_names(value) or []
            continue
        if not isinstance(value, dict):
            warnings.append(f"modes.{mode}: expected a list, '*' or an object")
            continue
        if "tools" in value:
            tools_value = value.get("tools")
            if tools_value is None or tools_value == "*":
                modes[mode] = None
            elif isinstance(tools_value, list):
                modes[mode] = _clean_names(tools_value) or []
            else:
                warnings.append(f"modes.{mode}.tools: expected a list or '*'")
        tier = str(value.get("tier") or "").strip()
        if tier:
            tiers[mode] = tier
        esc = str(value.get("escalate_to") or "").strip()
        if esc:
            escalate[mode] = esc
        label = str(value.get("label") or "").strip()
        if label:
            labels[mode] = label
        note = str(value.get("note") or "").strip()
        if note:
            notes[mode] = note

    default_mode = str(raw.get("default_mode") or "").strip() or BUILTIN_DEFAULT_MODE
    if default_mode not in VALID_MODES:
        warnings.append(f"default_mode: unknown {default_mode!r}; using chat")
        default_mode = BUILTIN_DEFAULT_MODE

    hidden = set(DEFAULT_HIDDEN_MODES)
    hidden_raw = raw.get("hidden_modes")
    if isinstance(hidden_raw, list):
        hidden = {str(x) for x in hidden_raw if str(x) in VALID_MODES}
    elif hidden_raw is not None:
        warnings.append("hidden_modes: expected a list")

    return modes, labels, hidden, default_mode, tiers, escalate, notes, warnings


def _normalize_meta(raw: Any) -> tuple[dict[str, dict[str, Any]], list[str]]:
    warnings: list[str] = []
    meta: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return meta, warnings
    for name, value in raw.items():
        if not isinstance(value, dict):
            warnings.append(f"tools.{name}: expected an object")
            continue
        entry: dict[str, Any] = {}
        for key in ("cmd", "desc", "source", "label"):
            if value.get(key) is not None:
                entry[key] = str(value[key])
        if entry:
            meta[str(name)] = entry
    return meta, warnings


def _normalize_tiers(raw: Any) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """The per-mode brain (tier) and escalation maps, from the built-in defaults.

    Each value is a brain name, or ``{"tier": name, "escalate_to": name}``.
    Unknown modes and empty names are reported and skipped, so the defaults stay
    in force. ``escalate_to`` is kept only when it names something.
    """
    warnings: list[str] = []
    tiers = dict(DEFAULT_MODE_TIERS)
    escalate = dict(DEFAULT_MODE_ESCALATE)
    if not isinstance(raw, dict):
        return tiers, escalate, warnings
    for mode, value in raw.items():
        if mode not in VALID_MODES:
            warnings.append(f"tiers.{mode}: unknown mode ignored")
            continue
        esc: Any = None
        if isinstance(value, dict):
            esc = value.get("escalate_to")
            value = value.get("tier")
        name = str(value or "").strip()
        if name:
            tiers[str(mode)] = name
        else:
            warnings.append(f"tiers.{mode}: expected a brain name, using the default")
        esc_name = str(esc or "").strip()
        if esc_name:
            escalate[str(mode)] = esc_name
    return tiers, escalate, warnings


def _normalize_router(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """The router knobs, seeded from the built-in defaults."""
    warnings: list[str] = []
    router = dict(DEFAULT_ROUTER)
    if not isinstance(raw, dict):
        return router, warnings
    after = raw.get("escalate_after")
    if after is not None:
        try:
            router["escalate_after"] = max(1, int(after))
        except (TypeError, ValueError):
            warnings.append(
                "router.escalate_after: expected an integer; using the default"
            )
    if "downgrade_trivial" in raw:
        router["downgrade_trivial"] = bool(raw.get("downgrade_trivial"))
    extras = set(raw) - set(DEFAULT_ROUTER)
    if extras:
        warnings.append(f"router: unknown keys ignored: {', '.join(sorted(extras))}")
    return router, warnings


def _normalize_budget(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """The per-turn cost cap, seeded from the built-in defaults.

    ``usd`` is the per-turn budget (``0`` = no cap); ``prices`` maps a
    ``"provider/model"`` or ``"provider"`` key to ``{"in": ..., "out": ...}``
    (USD per 1k tokens). A malformed entry is reported and skipped.
    """
    warnings: list[str] = []
    budget: dict[str, Any] = {"usd": 0.0, "prices": {}}
    if not isinstance(raw, dict):
        return budget, warnings
    try:
        budget["usd"] = max(0.0, float(raw.get("usd") or 0.0))
    except (TypeError, ValueError):
        warnings.append("budget.usd: expected a number; using 0 (no cap)")
    prices = raw.get("prices")
    if isinstance(prices, dict):
        clean: dict[str, dict[str, float]] = {}
        for key, entry in prices.items():
            if not isinstance(entry, dict):
                warnings.append(f"budget.prices.{key}: expected an object; skipped")
                continue
            try:
                clean[str(key)] = {
                    "in": max(0.0, float(entry.get("in") or 0.0)),
                    "out": max(0.0, float(entry.get("out") or 0.0)),
                }
            except (TypeError, ValueError):
                warnings.append(f"budget.prices.{key}: in/out must be numbers; skipped")
        budget["prices"] = clean
    elif prices is not None:
        warnings.append("budget.prices: expected an object; ignored")
    extras = set(raw) - set(DEFAULT_BUDGET)
    if extras:
        warnings.append(f"budget: unknown keys ignored: {', '.join(sorted(extras))}")
    return budget, warnings


def _normalize_ui(raw: Any) -> tuple[dict[str, dict[str, Any]], list[str]]:
    warnings: list[str] = []
    ui: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return ui, warnings
    for mode, value in raw.items():
        if not isinstance(value, dict):
            warnings.append(f"ui.{mode}: expected an object")
            continue
        entry: dict[str, Any] = {}
        if value.get("note"):
            entry["note"] = str(value["note"])
        if isinstance(value.get("tools"), list):
            entry["tools"] = _clean_names(value["tools"]) or []
        if entry:
            ui[str(mode)] = entry
    return ui, warnings


def reload_tool_config(force: bool = False) -> dict[str, Any]:
    """(Re)load the mode/model config and the tool-meta config when they change.

    ``freeda.modes.json`` (env → ``~/.freeda/modes.json`` → repo) owns modes,
    models, tiers, router and budget; ``freeda_tools.json`` keeps the per-tool
    display meta (``tools``). When no modes file exists the old
    ``freeda_tools.json`` keys are honoured, so a checkout without the new file
    behaves exactly as before. ``MODE_TOOL_NAMES`` is mutated in place because
    ``agent.py`` imports the dict object. A broken file keeps the last good
    config, so a typo never takes the agent down.
    """
    global HIDDEN_MODES, VISIBLE_MODES, DEFAULT_MODE, MODELS

    modes_path = active_modes_config_path()
    tools_path = active_tool_config_path()
    stamp = (_stamp(modes_path), _stamp(tools_path))
    if not force and _CONFIG_CACHE["loaded"] and stamp == _CONFIG_CACHE["stamp"]:
        return _CONFIG_CACHE["data"]

    warnings: list[str] = []
    modes_data, modes_failed = _read_config(modes_path)
    tools_data, tools_failed = _read_config(tools_path)
    if modes_path is not None and modes_path == tools_path:
        tools_data = modes_data
    if modes_failed or tools_failed:
        broken = modes_path if modes_failed else tools_path
        warnings.append(f"{broken}: unreadable")
        if _CONFIG_CACHE["loaded"]:
            _CONFIG_CACHE["stamp"] = stamp
            _CONFIG_CACHE["warnings"] = tuple(warnings)
            print(f"[tools] keeping last good config: {broken}", flush=True)
            return _CONFIG_CACHE["data"]

    source = modes_data or tools_data
    meta, meta_warnings = _normalize_meta(tools_data.get("tools"))
    ui, ui_warnings = _normalize_ui(source.get("ui"))
    warnings += meta_warnings + ui_warnings

    if modes_data:
        (modes, labels, hidden, default_mode, tiers, escalate, notes,
         mode_warnings) = _normalize_modes_config(modes_data)
        for mode, note in notes.items():
            ui.setdefault(mode, {})["note"] = note
    else:
        modes, mode_warnings = _normalize_modes(tools_data.get("modes"))
        tiers, escalate, tier_warnings = _normalize_tiers(tools_data.get("tiers"))
        mode_warnings += tier_warnings
        labels = dict(DEFAULT_MODE_LABELS)
        hidden = set(DEFAULT_HIDDEN_MODES)
        default_mode = BUILTIN_DEFAULT_MODE
    router, router_warnings = _normalize_router(source.get("router"))
    budget, budget_warnings = _normalize_budget(source.get("budget"))
    warnings += mode_warnings + router_warnings + budget_warnings

    MODE_TOOL_NAMES.clear()
    MODE_TOOL_NAMES.update(modes)
    TOOL_META.clear()
    TOOL_META.update(meta)
    UI_META.clear()
    UI_META.update(ui)
    MODE_TIERS.clear()
    MODE_TIERS.update(tiers)
    MODE_ESCALATE.clear()
    MODE_ESCALATE.update(escalate)
    MODE_LABELS.clear()
    MODE_LABELS.update(labels)
    ROUTER.clear()
    ROUTER.update(router)
    BUDGET.clear()
    BUDGET.update(budget)

    HIDDEN_MODES = frozenset(hidden)
    VISIBLE_MODES = tuple(m for m in VALID_MODES if m not in HIDDEN_MODES)
    DEFAULT_MODE = default_mode if default_mode in VALID_MODES else BUILTIN_DEFAULT_MODE
    MODELS = [str(m) for m in (modes_data.get("models") or []) if str(m)]

    data = {"modes": modes_data, "tools": tools_data}
    _CONFIG_CACHE.update({"stamp": stamp, "path": modes_path, "loaded": True,
                          "warnings": tuple(warnings), "data": data})
    if warnings:
        print("[tools] " + "; ".join(warnings), flush=True)
    if modes_path is not None or tools_path is not None:
        summary = ", ".join(
            f"{mode}:{'*' if names is None else len(names)}"
            for mode, names in modes.items()
        )
        print(f"[tools] modes {modes_path or '-'} · tools {tools_path or '-'} · {summary}",
              flush=True)
    return data


def tool_meta(name: str) -> dict[str, Any]:
    """Display metadata for one tool (empty dict when unknown)."""
    reload_tool_config()
    return dict(TOOL_META.get(str(name), {}))


def ui_note(mode: str) -> str:
    reload_tool_config()
    return str(UI_META.get(str(mode), {}).get("note", ""))


def tools_snapshot(modes: set[str],
                   discovered: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """Resolve the tools available for ``modes`` and merge config metadata.

    ``discovered`` entries only need a ``name`` (and optionally
    ``description``). Returns ``{"tools": [...], "missing": [...]}`` where
    ``missing`` is declared in the config but not currently loaded.
    """
    reload_tool_config()
    allowed = combined_tools(modes)
    found = {
        str(item.get("name", "")): item
        for item in (discovered or [])
        if item.get("name")
    }

    if allowed is None:
        names = list(found)
    elif allowed == []:
        names = []
    else:
        names = [name for name in allowed if name in found]

    tools: list[dict[str, Any]] = []
    for name in names:
        meta = TOOL_META.get(name, {})
        item = found.get(name, {})
        tools.append({
            "name": name,
            "desc": meta.get("desc") or str(item.get("description", "")),
            "cmd": meta.get("cmd", ""),
            "source": meta.get("source", ""),
            "available": True,
        })

    missing: list[dict[str, Any]] = []
    if isinstance(allowed, list):
        seen = set(names)
        for name in allowed:
            if name in seen or name in found:
                continue
            meta = TOOL_META.get(name, {})
            missing.append({
                "name": name,
                "desc": meta.get("desc", ""),
                "cmd": meta.get("cmd", ""),
                "source": meta.get("source", ""),
                "available": False,
            })
    return {"tools": tools, "missing": missing}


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

# Reverse of the dominant-mode rule in _TOGGLE_TO_MODE, for callers that only
# know a single mode name (e.g. the switch_mode tool).
MODE_TO_TOGGLES = {
    "chat": (False, False, False),
    "plan": (True,  False, False),
    "work": (False, True,  False),
    "code": (False, False, True),
}


def toggles_for_mode(mode: str) -> tuple[bool, bool, bool]:
    """Map a single mode name to the orb's (brain, work, code) toggles."""
    name = str(mode or "").strip().lower()
    return MODE_TO_TOGGLES.get(name, MODE_TO_TOGGLES[DEFAULT_MODE])


def active_modes_from_toggles(brain: bool, work: bool, code: bool) -> set[str]:
    return _TOGGLE_TO_MODE[(bool(brain), bool(work), bool(code))]


def combined_tools(modes: set[str]) -> Optional[list[str]]:
    """Union of tool names across active modes. None = all tools, [] = no tools.

    An exclusive mode (guest/review/research/ambient) owns the turn on its own:
    the other modes in the set cannot widen its allowlist. That is what keeps a
    read-only turn read-only even though the bridge always adds ``chat``.
    """
    reload_tool_config()
    for strict in EXCLUSIVE_MODES:
        if strict in modes:
            tools = MODE_TOOL_NAMES.get(strict)
            return list(tools) if isinstance(tools, list) else tools
    if "code" in modes:
        # Native code mode (Phase C2) runs code turns on PyClaw, so the code
        # toolset is Freeda's own; with the flag off the OpenCode backend
        # handles its own tools and this stays exactly as C1 left it.
        return list(NATIVE_CODE_TOOLS) if code_native() else []
    if "work" in modes:
        return None  # all tools
    allowed: set[str] = set()
    for m in modes:
        tools = MODE_TOOL_NAMES.get(m)
        if tools is None:
            return None
        allowed.update(tools)
    return sorted(allowed)


def winning_mode(modes: set[str]) -> str:
    """The mode a turn's routing is keyed on when several are active.

    The strongest wins, in the historical order code > terminal > work > plan >
    chat, defaulting to chat when none is recognised.
    """
    for mode in _MODE_TIER_PRECEDENCE:
        if mode in modes:
            return mode
    return "chat"


def mode_policy(modes: set[str]) -> tuple[str, Optional[str]]:
    """The ``(tier, escalate_to)`` policy for these modes.

    ``tier`` is the brain/tier that serves an ordinary turn; ``escalate_to`` is
    the stronger tier the router reaches for when a turn is failing, or ``None``
    when the mode does not escalate. Reads the live config, so an edit applies.
    """
    reload_tool_config()
    mode = winning_mode(modes)
    tier = MODE_TIERS.get(mode) or DEFAULT_MODE_TIERS.get(mode, "base")
    return tier, MODE_ESCALATE.get(mode)


def brain_for_modes(modes: set[str]) -> str:
    """Which brain (or tier) serves these modes — a thin shim over the policy.

    Reads ``MODE_TIERS`` (editable in ``freeda_tools.json`` under ``tiers``),
    falling back to the historical mapping: code -> code, terminal -> terminal,
    plan/work -> think, else base. A configured tier name (main/deep/fast/
    utility/vision) resolves through ``brains.py``, where a tier inherits a
    core chain until it is given its own. Single source of truth, read by
    ``local_qwen_client`` and ``workspace`` callers.
    """
    return mode_policy(modes)[0]


def needs_memory(modes: set[str]) -> bool:
    return bool(modes & {"plan", "work", "terminal", "code"})


def memory_allowed(modes: set[str]) -> bool:
    """Whether a turn may load long-term memory.

    Guest and ambient turns never do: a guest answers from this conversation
    only, and an ambient turn should not carry the owner's memory into a
    background message. Every other mode keeps today's behaviour.
    """
    return not (modes & {"guest", "ambient"})


# Short per-mode instruction appended to the system prompt. Only the P5 modes
# have one, so existing turns are byte-identical.
MODE_NOTES: dict[str, str] = prompts.values("mode.notes")


def mode_note(modes: set[str]) -> str:
    """The instruction line for these modes, or ``""`` for no note."""
    note = MODE_NOTES.get(winning_mode(modes))
    return f"\n\nMode note: {note}" if note else ""


def needs_tools(modes: set[str]) -> bool:
    """Whether these modes expose any tools (follows the editable config).

    ``combined_tools`` returns None for "all tools", [] for "none", or a list.
    Previously this hardcoded {plan, work}, which silently dropped the tools
    configured for chat mode.
    """
    allowed = combined_tools(modes)
    return allowed is None or len(allowed) > 0


_CODE_BACKEND_NAMES = {"opencode": "OpenCode", "copilot": "Copilot", "codex": "Codex"}


def code_label() -> str:
    """Code-mode label naming the selected code backend."""
    try:
        from freeda_app.runtime import code_backend

        name = _CODE_BACKEND_NAMES.get(code_backend.backend(), "OpenCode")
    except Exception:
        name = "OpenCode"
    return f"{name} · code mode"


def label_for_modes(modes: set[str]) -> str:
    if "code" in modes:
        return code_label()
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
    if mode == "code":
        return code_label()
    return MODE_LABELS.get(mode, MODE_LABELS[DEFAULT_MODE])


def route_name(brain: bool, work: bool) -> str:
    """Legacy helper: the orb's two toggles map to a mode name."""
    return _TOGGLE_TO_MODE[(bool(brain), bool(work))]


def tools_for_mode(mode: str, tools: List[Any]) -> List[Any]:
    """Filter a discovered tool list by mode. `None` = allow all."""
    reload_tool_config()
    allowed = MODE_TOOL_NAMES.get(mode)
    if allowed is None:
        return list(tools)
    allowed_set = set(allowed)
    return [t for t in tools if getattr(t, "name", "") in allowed_set]
