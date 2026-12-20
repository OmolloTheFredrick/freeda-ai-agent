"""Phase 8a (§15.1–§15.2): the agent-tier policy and computed narrowing.

"One file declares what the main agent, sub-agents and sub-sub-agents may do, for
both engines, with narrowing computed by code." This module is that file's
loader and its algebra; spawning and the OpenCode compile are §15.3 (Phase 8b),
so nothing here starts a sub-agent. What it does do is answer, soundly:

* **Computed, not trusted.** A child grant is built from its tier *inside* the
  parent's grant, and every check walks the whole ancestry (:class:`AgentGrant`
  carries its ancestors). So a sub-sub-agent cannot call a tool its parent lacks
  even when its own tier allows it -- the acceptance test for §15.2.
* **No self-escalation, at any tier.** Tools that edit permissions or this file
  are stripped from every grant (:data:`SELF_ESCALATION`); they exist only as
  owner CLI commands.
* **Depth is refused, not clamped.** :func:`spawn` raises :class:`SpawnRefused`
  past ``max_depth`` (or a spent child budget) and names the gate.
* **Approvals bubble.** A sub-agent never approves: its ``approvals`` is always
  ``"bubble"``, so a request goes to the parent and then to the owner.

The schema mirrors OpenCode's rules (deny wins, path globs, ``@group`` refs) so
the same file can compile to it in Phase 8b. ``@group`` names resolve against
the access config's groups, extended by :data:`BUILTIN_GROUPS`.

Standard library only.
"""
from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from . import access, paths

#: Depth to assume when ``agents.toml`` sets none (spec §15.1, §7 decision 5).
DEFAULT_MAX_DEPTH = 3
#: The tier that acts as the root when the file names no ``root``.
DEFAULT_ROOT = "main"

#: Tools that edit permissions or this policy file. No agent tier may use them at
#: any depth -- they exist only as owner CLI commands (§15.2).
SELF_ESCALATION: tuple[str, ...] = (
    "agents_schema_set", "agents_*", "access_*", "policy_*",
    "brain_set", "brain_*", "permission_*", "*_grant",
)

#: ``@group`` names usable in a tier even when the access config defines none.
#: The access config's groups extend these, and its names win on a clash.
BUILTIN_GROUPS: dict[str, tuple[str, ...]] = {
    "read_only": ("read", "read_*", "file_read", "file_read_*", "web_*",
                  "search", "recall", "memory_inspect", "memory_snapshot",
                  "project_chronicle", "session_*", "identity_get"),
}

_TOP_KEYS = {"version", "max_depth", "root", "tiers"}
_TIER_KEYS = {"tools", "deny", "memory_scopes", "approvals", "spawn", "limits"}
_SPAWN_KEYS = {"max_children", "max_concurrent"}
_LIMIT_KEYS = {"tokens", "seconds"}

_CACHE: dict[str, tuple[int, int, "AgentPolicy | None"]] = {}


class AgentPolicyError(ValueError):
    """``config/agents.toml`` is present but invalid; refuse to start."""


class SpawnRefused(RuntimeError):
    """A spawn was refused; ``gate`` names what refused it (spec §15.3)."""

    def __init__(self, gate: str, reason: str) -> None:
        super().__init__(reason)
        self.gate = gate
        self.reason = reason


# --------------------------------------------------------------------------- schema

@dataclass(frozen=True)
class AgentTier:
    """One ``[tiers.<name>]`` block, exactly as written."""

    name: str
    tools: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    memory_scopes: tuple[str, ...] = ("all",)
    approvals: str = "bubble"
    max_children: int = 0
    max_concurrent: int = 0
    tokens: int = 0
    seconds: int = 0


@dataclass(frozen=True)
class AgentPolicy:
    """A parsed ``agents.toml``: the depth ceiling and the tier table."""

    max_depth: int
    tiers: dict[str, AgentTier]
    path: Path
    root: str = DEFAULT_ROOT


# --------------------------------------------------------------------------- load

def config_path() -> Path:
    return paths.home() / "config" / "agents.toml"


def clear_cache() -> None:
    """Forget cached policies (tests call this after rewriting the file)."""
    _CACHE.clear()


def load_policy(path: Path | None = None) -> Optional[AgentPolicy]:
    """Load ``config/agents.toml``, or ``None`` when it does not exist.

    Cached by path + (mtime, size); raises :class:`AgentPolicyError` on a bad
    file rather than guessing.
    """
    p = Path(path) if path is not None else config_path()
    key = str(p)
    try:
        st = p.stat()
    except OSError:
        _CACHE.pop(key, None)
        return None
    hit = _CACHE.get(key)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    cfg = _parse(tomllib.loads(p.read_text(encoding="utf-8")), p)
    _CACHE[key] = (st.st_mtime_ns, st.st_size, cfg)
    return cfg


def _as_str_list(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise AgentPolicyError(f"{where} must be a list of strings")
    return tuple(value)


def _as_int(value: Any, where: str, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise AgentPolicyError(f"{where} must be a non-negative integer")
    return int(value)


def _parse(data: dict, path: Path) -> AgentPolicy:
    unknown = set(data) - _TOP_KEYS
    if unknown:
        raise AgentPolicyError(f"{path.name}: unknown keys {sorted(unknown)}")
    if data.get("version") != 1:
        raise AgentPolicyError(f"{path.name}: version must be 1")
    max_depth = _as_int(data.get("max_depth"), "max_depth", DEFAULT_MAX_DEPTH)
    root = str(data.get("root") or DEFAULT_ROOT)

    tiers: dict[str, AgentTier] = {}
    for name, raw in (data.get("tiers") or {}).items():
        if not isinstance(raw, dict):
            raise AgentPolicyError(f"tier {name!r} must be a table")
        extra = set(raw) - _TIER_KEYS
        if extra:
            raise AgentPolicyError(f"tier {name!r}: unknown keys {sorted(extra)}")
        spawn = raw.get("spawn") or {}
        if not isinstance(spawn, dict):
            raise AgentPolicyError(f"tier {name!r}.spawn must be a table")
        if set(spawn) - _SPAWN_KEYS:
            raise AgentPolicyError(
                f"tier {name!r}.spawn: unknown keys {sorted(set(spawn) - _SPAWN_KEYS)}")
        limits = raw.get("limits") or {}
        if not isinstance(limits, dict):
            raise AgentPolicyError(f"tier {name!r}.limits must be a table")
        if set(limits) - _LIMIT_KEYS:
            raise AgentPolicyError(
                f"tier {name!r}.limits: unknown keys {sorted(set(limits) - _LIMIT_KEYS)}")
        tiers[name] = AgentTier(
            name=name,
            tools=_as_str_list(raw.get("tools"), f"tier {name}.tools"),
            deny=_as_str_list(raw.get("deny"), f"tier {name}.deny"),
            memory_scopes=(_as_str_list(raw.get("memory_scopes"),
                                        f"tier {name}.memory_scopes") or ("all",)),
            approvals=str(raw.get("approvals") or "bubble"),
            max_children=_as_int(spawn.get("max_children"),
                                 f"tier {name}.spawn.max_children"),
            max_concurrent=_as_int(spawn.get("max_concurrent"),
                                   f"tier {name}.spawn.max_concurrent"),
            tokens=_as_int(limits.get("tokens"), f"tier {name}.limits.tokens"),
            seconds=_as_int(limits.get("seconds"), f"tier {name}.limits.seconds"),
        )

    if root not in tiers:
        raise AgentPolicyError(f"root tier {root!r} is not defined")
    return AgentPolicy(max_depth=max_depth, tiers=tiers, path=path, root=root)


# --------------------------------------------------------------------------- groups

def _groups(policy: Optional[AgentPolicy] = None) -> dict[str, tuple[str, ...]]:
    """``@group`` definitions: the access config's, over the built-ins."""
    merged = dict(BUILTIN_GROUPS)
    try:
        cfg = access.load_config()
    except Exception:  # noqa: BLE001 - a bad access config is not ours to raise
        cfg = None
    if cfg is not None:
        merged.update(cfg.groups)
    return merged


def expand(patterns: Iterable[str],
           groups: Optional[Mapping[str, tuple[str, ...]]] = None) -> list[str]:
    """Expand ``@group`` refs; an unknown group expands to nothing (fail closed)."""
    table = _groups() if groups is None else groups
    out: list[str] = []
    for pat in patterns:
        ref = str(pat)
        if ref.startswith("@"):
            out.extend(table.get(ref[1:], ()))
        else:
            out.append(ref)
    return out


def _matches(name: str, patterns: Iterable[str]) -> bool:
    low = str(name).lower()
    return any(fnmatch.fnmatch(low, str(pat).lower()) for pat in patterns)


# --------------------------------------------------------------------------- grants

@dataclass(frozen=True)
class AgentGrant:
    """A computed grant: a tier already narrowed by its whole ancestry.

    ``allows`` is what :func:`freeda_core.policy.decide` calls at gate 4. It
    checks this grant *and every ancestor*, so a child can never exceed a parent
    even when the two tier configs disagree.
    """

    tier: str
    depth: int
    allow: tuple[str, ...]
    deny: tuple[str, ...] = ()
    memory_scopes: tuple[str, ...] = ("all",)
    approvals: str = "bubble"
    max_children: int = 0
    max_concurrent: int = 0
    tokens: int = 0
    seconds: int = 0
    parent: str = ""
    path: str = ""
    ancestors: tuple["AgentGrant", ...] = ()

    # -- the policy gate ---------------------------------------------------

    def _self_allows(self, tool: str) -> bool:
        low = str(tool).lower()
        if _matches(low, SELF_ESCALATION):
            return False
        if _matches(low, self.deny):
            return False
        return "*" in self.allow or _matches(low, self.allow)

    def allows(self, tool: str) -> bool:
        """May this agent use ``tool``? True only if it and every ancestor allow it."""
        if not self._self_allows(tool):
            return False
        return all(ancestor._self_allows(tool) for ancestor in self.ancestors)

    def denial_reason(self, tool: str) -> str:
        """A short reason for a denial, naming the tier that blocked it."""
        low = str(tool).lower()
        if _matches(low, SELF_ESCALATION):
            return f"{tool} cannot be granted to any agent tier (no self-escalation)"
        for grant in (self, *self.ancestors):
            if _matches(low, grant.deny):
                return f"tier {grant.tier!r} denies {tool}"
        for grant in (self, *self.ancestors):
            if not grant._self_allows(tool):
                return f"tier {grant.tier!r} does not grant {tool}"
        return f"{tool} is not granted"

    @property
    def can_spawn(self) -> bool:
        return self.max_children > 0

    @property
    def lineage(self) -> str:
        return self.path or self.tier


def _intersect_scopes(parent: Iterable[str], tier: Iterable[str]) -> tuple[str, ...]:
    """Memory scopes a child may read: the intersection, parent-first order."""
    child = tuple(dict.fromkeys(str(s) for s in tier))
    parent_set = set(str(s) for s in parent)
    if "all" in parent_set:
        return child or ("all",)
    kept = tuple(s for s in child if s in parent_set)
    return kept or ()


def narrow(policy: AgentPolicy, parent: AgentGrant, tier_name: str,
           groups: Optional[Mapping[str, tuple[str, ...]]] = None) -> AgentGrant:
    """The grant for spawning ``tier_name`` *from* ``parent`` (no depth check).

    The child's allow/deny are the tier's own patterns; the parent's constraints
    ride along in ``ancestors`` (so they are enforced at decision time), and the
    child's memory scopes, spawn budget, concurrency and approvals are narrowed
    here so they cannot exceed the parent's even before a tool is named.
    """
    tier = policy.tiers.get(tier_name)
    if tier is None:
        raise SpawnRefused("agent", f"tier {tier_name!r} is not defined")
    table = _groups(policy) if groups is None else groups
    allow = tuple(dict.fromkeys(expand(tier.tools, table)))
    deny = tuple(dict.fromkeys([*parent.deny, *expand(tier.deny, table)]))
    depth = parent.depth + 1
    return AgentGrant(
        tier=tier_name,
        depth=depth,
        allow=allow,
        deny=deny,
        memory_scopes=_intersect_scopes(parent.memory_scopes, tier.memory_scopes),
        approvals="bubble",  # a sub-agent never approves (§15.2)
        max_children=min(tier.max_children, max(0, parent.max_children - 1)),
        max_concurrent=min(tier.max_concurrent, parent.max_concurrent)
        if parent.max_concurrent else tier.max_concurrent,
        tokens=tier.tokens,
        seconds=tier.seconds,
        parent=parent.tier,
        path=f"{parent.path or parent.tier}.{tier_name}",
        ancestors=(*parent.ancestors, parent),
    )


def root_grant(policy: AgentPolicy,
               groups: Optional[Mapping[str, tuple[str, ...]]] = None) -> AgentGrant:
    """The grant the top-level agent runs under (depth 0, no ancestors)."""
    tier = policy.tiers[policy.root]
    table = _groups(policy) if groups is None else groups
    return AgentGrant(
        tier=tier.name,
        depth=0,
        allow=tuple(dict.fromkeys(expand(tier.tools, table))),
        deny=tuple(dict.fromkeys(expand(tier.deny, table))),
        memory_scopes=tier.memory_scopes,
        approvals=tier.approvals,
        max_children=tier.max_children,
        max_concurrent=tier.max_concurrent,
        tokens=tier.tokens,
        seconds=tier.seconds,
        parent="",
        path=tier.name,
        ancestors=(),
    )


def spawn(policy: AgentPolicy, parent: AgentGrant, tier_name: str,
          groups: Optional[Mapping[str, tuple[str, ...]]] = None) -> AgentGrant:
    """Compute the child grant, refusing past the depth or child budget (§15.2)."""
    if parent.depth + 1 > policy.max_depth:
        raise SpawnRefused("depth",
                           f"depth {parent.depth + 1} exceeds max_depth {policy.max_depth}")
    if parent.max_children <= 0:
        raise SpawnRefused("spawn", f"tier {parent.tier!r} may not spawn children")
    return narrow(policy, parent, tier_name, groups=groups)


def can_spawn(policy: AgentPolicy, parent: AgentGrant, tier_name: str) -> tuple[bool, str]:
    """``(allowed, reason)`` for a prospective spawn, without raising."""
    try:
        spawn(policy, parent, tier_name)
        return True, ""
    except SpawnRefused as exc:
        return False, f"{exc.gate}: {exc.reason}"


def explain(grant: AgentGrant) -> dict[str, Any]:
    """A plain dict for ``policy explain`` / an agent-tier display."""
    return {
        "tier": grant.tier,
        "depth": grant.depth,
        "lineage": grant.lineage,
        "parent": grant.parent,
        "allow": list(grant.allow),
        "deny": list(grant.deny),
        "memory_scopes": list(grant.memory_scopes),
        "approvals": grant.approvals,
        "max_children": grant.max_children,
        "max_concurrent": grant.max_concurrent,
        "tokens": grant.tokens,
        "seconds": grant.seconds,
    }
