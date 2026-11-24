# 0031: Snapshot/chronicle module, cache and exact invalidation

- Date: 2026-11-24
- Status: accepted
- Source: base-plan Phase 7, spec §14 ("chronicle and snapshot on demand")

## Question
Phase 7 says "snapshot and chronicle on demand with a cache TTL", but leaves the
placement and the invalidation mechanism open. The spec file map puts "search,
drill-down, on-demand snapshots" in `recall.py` and `memory_snapshot` in
`recall_tools.py`. Where should the Phase 7 code live, what exactly invalidates
a cached overview, and how is a stale one served without blocking a turn?

## Finding
- There was no snapshot or chronicle code at all (`grep snapshot|chronicle`
  found only unrelated uses). The plan's §14 wording is "chapter, not
  implementation", so the module boundary is ours to choose.
- Invalidation can only be exact if a cache entry remembers the ids it was
  built from. The Phase 6 store already records provenance through `sources`,
  and the `turn_id` prerequisite (commit `22e2932`) means a live fact now
  carries a real source turn, so "forget X" reaches it.
- Summaries carry **no scope column** (`archive.py` `summaries` schema); the
  scope a reader may see is the scope of the turns a summary covers. Facts *do*
  carry scope, and `mem.search` already applies the reader's `memory_scopes`
  inside the query (`mem._allowed_scopes` / `_scope_clause`).

## Decision
**Placement.** The logic lives in a new `freeda_core/snapshot.py`; the tool
adapters (`memory_snapshot`, `project_chronicle`) live in
`memory_tier_tools.py` beside the existing memory-tier tools. This follows the
Phase 7 working brief over the spec file map, and keeps the adapter next to the
store it reads. Recorded here because it deviates from §14's `recall.py`.

**Cache.** One file per principal, `<principal_root>/snapshots.json`, written
through `paths.write_private` (0600, atomic). Entries are keyed `scope|project`
and each records `built`, `expires`, `text`, `token_count`, and the
`fact_ids`/`summary_ids` it was built from. TTL is `FREEDA_SNAPSHOT_TTL`
(default 3600s).

**Inputs.** Only active, non-tainted, reader-visible facts
(`mem.search(..., statuses=("active",), include_tainted=False)`) and non-stale
summaries whose covered turns the reader may all read
(`archive.summary_scopes`, a new helper that derives a summary's scope from its
turns). Proposed, rejected and superseded rows never appear.

**Invalidation is exact and event-driven.** `snapshot.invalidate` drops only the
entries whose recorded ids intersect the changed ids. It is called from the
write paths — `mem.accept` / `reject` / `supersede` / `forget` and
`archive.forget` / `mark_stale` — each wrapped so cache upkeep can never break a
write. A missed change is still caught by the read-time comparison of cached ids
against the current active-fact and non-stale-summary ids.

**Never serve removed content.** On a cache hit with unchanged ids and TTL
intact, the body is returned with no summariser call. If the ids changed, the
cached body might still name removed material, so the call returns a plain
pointer list instead (the entries were already evicted in practice). On a
TTL-only expiry the cached body is accurate, so it is served marked stale while
an optional background refresh runs (`background=True`). Generation is a cheap
deterministic digest unless a `summariser` is injected; wiring the utility tier
is deliberately left as an injectable hook, mirroring chat compaction's
`heuristic_summary` default.

**Budget.** Input to generation is capped (`FREEDA_SNAPSHOT_INPUT_CHARS`,
default 24 000) and the rendered text is capped to
`compaction.handover_cap(provider, model)` (~15% of the model window), with a
`token_count ≈ chars/4` carried on the result.

## Consequence
- `freeda_core/snapshot.py`, `tests/test_snapshot.py` (12 tests),
  `scripts/eval_memory.py` gains four §14 checks (41/41), and
  `archive.summary_scopes`.
- Tools `memory_snapshot` and `project_chronicle` are registered in the chat /
  plan / research / review allowlists (`context.DEFAULT_MODE_TOOL_NAMES`) and in
  `agent.select_tools`.
- The utility-model summariser is a best-effort follow-up: until a tier-routed
  callable is passed in, snapshots are deterministic and make no model call,
  which keeps the "cache hit costs no model call" guarantee trivially true.
