"""Tool/mode configuration: discovery, reading and normalisation.

Extracted from ``context`` — the config-file candidates, the tolerant reader
and every ``_normalize_*`` pass that turns the raw JSON into the shape the
runtime consumes. Pure functions plus small path helpers; ``context`` imports
them back for ``reload_tool_config``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from freeda_app.runtime.context import (
    BUILTIN_DEFAULT_MODE,
    DEFAULT_BUDGET,
    DEFAULT_HIDDEN_MODES,
    DEFAULT_MODE_ESCALATE,
    DEFAULT_MODE_LABELS,
    DEFAULT_MODE_TIERS,
    DEFAULT_MODE_TOOL_NAMES,
    DEFAULT_ROUTER,
    TOOLS_CONFIG_NAME,
    VALID_MODES,
)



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




def _modes_candidates() -> list[Path]:
    """Where ``freeda.modes.json`` is looked for: env, user file, then repo."""
    paths: list[Path] = []
    override = os.environ.get("FREEDA_MODES_CONFIG")
    if override:
        paths.append(Path(override).expanduser())
    paths.append(Path.home() / ".freeda" / "modes.json")
    from freeda_app.runtime import context as _ctx  # call-time lookup: tests
    # monkeypatch the facade constant
    paths.append(Path(__file__).resolve().parent.parent / "data" / _ctx.MODES_CONFIG_NAME)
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

