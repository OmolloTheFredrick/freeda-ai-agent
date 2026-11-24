# 0033: Agent-tier policy and computed narrowing (Phase 8a)

- Date: 2026-11-24
- Status: accepted
- Source: spec §15.1–§15.2; Phase 7 review ("Proceed with Phase 8a")

## Question

The plan lists "Phase 8 — agent policy + spawn" as one unit (§15). The owner
asked for "Phase 8a" without defining it, and §15 has three parts: the
`agents.toml` schema, the narrowing algebra, and the spawning/enforcement. What
is the smallest complete slice, and how is narrowing made sound when tier files
and the parent's effective grant can disagree?

## Finding

- `[tiers.sub]` may allow a tool its parent lacks; the §15 acceptance is exactly
  "a sub-sub-agent cannot call a tool its parent lacks, even if its own tier
  allows it".
- Patterns (`web_*`, `@read_only`) cannot be intersected by identity: pattern
  algebra is not sound. Enforcing every ancestor at decision time is.
- `policy.decide` already has a gate-4 hook (`agent.allows(tool)`), so the
  schema + narrowing can ship with no change to the decision surface.
- Spawning in PyClaw (`agent_spawn_tools.py`) and the OpenCode permission
  compile need a live sub-agent run and a principal threaded through a
  subprocess (C6). That is §15.3 and is not verifiable in this slice.

## Consequence

- **8a = §15.1 + §15.2** (this record); **8b = §15.3** (spawn tool + OpenCode
  compile), deferred.
- New `freeda_core/agents.py`: `AgentTier`, `AgentPolicy`, `AgentGrant`. Loads
  `config/agents.toml` (validated like `access.toml`, cached by mtime+size).
  `root_grant` builds depth-0; `narrow`/`spawn` compute a child grant; `spawn`
  raises `SpawnRefused` past `max_depth`, from a spent child budget, or for an
  unknown tier, naming the gate.
- **Computed, not trusted.** `AgentGrant` carries its whole ancestry and
  `allows(tool)` checks itself *and every ancestor*, so the acceptance holds
  regardless of how the tier patterns are written. `denial_reason` names the
  tier that blocked.
- **No self-escalation at any tier.** `SELF_ESCALATION` (`agents_*`, `access_*`,
  `brain_*`, `permission_*`, `*_grant`, …) is stripped from every grant, even
  ``main``.
- Memory scopes intersect parent-first; approvals for any sub-agent are fixed to
  `"bubble"` (a sub-agent never approves); spawn budgets shrink by one parent
  slot and never exceed the tier's.
- `@group` refs expand against the access config's groups over `BUILTIN_GROUPS`
  (`read_only`), so a tier file is useful with or without an `access.toml`.
- `policy.decide` gate 4 now surfaces `AgentGrant.denial_reason` in the decision.
- Deferred to 8b: `agent_spawn_tools.py`, the OpenCode permission compile, and
  the audit-on-denial wiring for spawns.

Tests: `tests/test_agents.py` (16). `pytest` 551 passed (was 535); `eval_memory`
41/41; `eval_recall` 11/11.
