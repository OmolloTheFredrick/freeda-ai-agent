"""The single policy decision function (Phase 1).

``decide`` answers "may this principal use this tool in this mode?" and names
the gate that decided, so ``list_all_tools`` can explain a block. Gates run in
order and the first denial wins:

  1. mode allowlist (from ``context.combined_tools``)
  2. role modes / allow / deny
  3. principal-level overrides (reserved; none in config yet)
  4. agent-tier grant (Phase 8; see :mod:`freeda_core.agents`)
  5. taint rules (Phase 4; stubbed via ``tainted``)

Compatibility mode (no ``access.toml``): owners may use everything, everyone
else is denied.

Standard library only.
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Any

from . import access


# Read-only modes: research and review may read and fetch, but never act.
# This is enforced here as well as by their allowlists, so a config that adds a
# write tool back cannot quietly turn a read-only mode into an acting one.
READ_ONLY_MODES: frozenset[str] = frozenset({"research", "review"})

# Tool-name patterns that change state. Matched case-insensitively.
SIDE_EFFECT_PATTERNS: tuple[str, ...] = (
    "write", "edit", "apply_patch", "exec", "bash", "shell",
    "media", "media_*", "email", "email_*", "mpesa_*", "jira_create",
    "*_set", "*_add", "*_create", "*_update", "*_delete", "*_remove",
    "*_clear", "*_done", "*_resolve", "forget", "remember",
    "compact_now", "session_summarise", "reflection_run", "skill_used",
    "reach_*", "git_push", "git_commit",
    "notifications",
    "reminders",
    "task_planner",
    "calendar",
    "career_profile",
    "career_jobs",
    "career_briefing",
    "career_tailor",
    "career_apply",
)


def is_side_effect(tool: str) -> bool:
    """Whether ``tool`` changes state (write/send/play/commit/remember...)."""
    return _matches(str(tool), list(SIDE_EFFECT_PATTERNS))


@dataclass(frozen=True)
class Decision:
    allowed: bool
    gate: str      # mode | role | principal | agent | taint | none
    reason: str


def expand(patterns: tuple[str, ...], groups: dict[str, tuple[str, ...]]) -> list[str]:
    """Expand ``@group`` references to their tool patterns."""
    out: list[str] = []
    for pat in patterns:
        if pat.startswith("@"):
            out.extend(groups.get(pat[1:], ()))
        else:
            out.append(pat)
    return out


def _matches(name: str, patterns: list[str]) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatch(low, pat.lower()) for pat in patterns)


def decide(
    tool: str,
    *,
    mode: str,
    principal: access.Principal,
    config: access.AccessConfig | None = None,
    mode_tools: list[str] | None = None,
    tainted: bool = False,
    agent: Any = None,
) -> Decision:
    """Decide whether ``principal`` may use ``tool`` in ``mode``."""
    # Gate 0: read-only modes. No side-effect tool may run in research/review,
    # whatever the allowlist says.
    if mode in READ_ONLY_MODES and is_side_effect(tool):
        return Decision(False, "mode",
                        f"{tool} is a side-effect tool; {mode} mode is read-only")

    # Gate 1: mode allowlist. None means "all tools in this mode".
    if mode_tools is not None and tool not in mode_tools:
        return Decision(False, "mode", f"{tool} is not available in {mode} mode")

    # Compatibility mode: no access.toml at all.
    if config is None:
        if principal.role == "owner":
            return Decision(True, "none", "owner-only compatibility mode (no access.toml)")
        return Decision(False, "role", "no access.toml: only the owner is allowed")

    # Gate 2: role.
    role = config.roles.get(principal.role)
    if role is None:
        return Decision(False, "role", f"role {principal.role!r} is not defined")
    if role.modes and mode not in role.modes:
        return Decision(False, "role", f"role {principal.role!r} is not allowed in {mode} mode")
    allow = expand(role.allow, config.groups)
    deny = expand(role.deny, config.groups)
    if _matches(tool, deny):
        return Decision(False, "role", f"{tool} is denied for role {principal.role!r}")
    if "*" not in allow and not _matches(tool, allow):
        return Decision(False, "role", f"{tool} is not allowed for role {principal.role!r}")

    # Gate 3: principal-level overrides (reserved; config carries none yet).

    # Gate 4: agent-tier grant (Phase 8). ``agent`` is a computed AgentGrant,
    # already narrowed by its whole ancestry, so this single check enforces
    # "a child can never exceed its parent" (spec §15.2).
    grants = getattr(agent, "allows", None)
    if callable(grants) and not grants(tool):
        detail = getattr(agent, "denial_reason", None)
        reason = detail(tool) if callable(detail) else ""
        return Decision(False, "agent", reason or "the agent tier does not grant this tool")

    # Gate 5: taint (Phase 4).
    if tainted:
        return Decision(False, "taint", "tainted turns may not use this tool")

    return Decision(True, "none", "allowed")


def explain(tool: str, **kwargs: Any) -> Decision:
    """Same decision as :func:`decide`; kept as the display-facing name."""
    return decide(tool, **kwargs)


def filter_tools(
    tools: list[Any],
    *,
    mode: str,
    principal: access.Principal,
    config: access.AccessConfig | None = None,
    mode_tools: list[str] | None = None,
    tainted: bool = False,
    agent: Any = None,
) -> tuple[list[str], list[tuple[str, Decision]]]:
    """Split tool names/objects into ``(allowed_names, [(name, Decision)])``."""
    allowed: list[str] = []
    blocked: list[tuple[str, Decision]] = []
    for item in tools:
        name = item if isinstance(item, str) else getattr(item, "name", str(item))
        decision = decide(name, mode=mode, principal=principal, config=config,
                          mode_tools=mode_tools, tainted=tainted, agent=agent)
        if decision.allowed:
            allowed.append(name)
        else:
            blocked.append((name, decision))
    return allowed, blocked
