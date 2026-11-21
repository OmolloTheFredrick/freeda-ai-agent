# 0015: Long-term memory lives in a new per-principal `memory.db`

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §3.3, §4.1–4.2, §5; tiers doc §3.3

## Question
Does ``mem`` replace the aimemory MCP server, and how do writes, reads and the
one-release migration behave?

## Finding
Decision `0011` already established that aimemory cannot hold the metadata the
tiers doc needs (kind, scope, status, `use_count`, `salience`, supersession),
so the long-term store is a new module, not a change to the aimemory server.
Three things then have to be pinned down:

- **Write policy** (tiers doc §5): an owner-explicit, untainted `remember` is
  `active` at once; anything inferred or from a tainted turn is only
  `proposed`, for the M4 inbox to decide. Redaction is the same Phase 4 rule as
  the archive, applied on the way in, so a secret is never stored or indexed.
- **Read defaults**: recall offers `active` and `proposed` items (proposed
  labelled), never `superseded`/`stale`/`rejected` as current, and applies
  `scope` inside the FTS query exactly as `archive.py` does.
- **Migration**: aimemory rows map to `mem` with `kind` from the first known
  tag (else `fact`) and `status='active'`; each migrated row records
  `mem_events(event='migrated', detail=<aimemory id>)` so a second run is a
  no-op.

## Decision
- New `freeda_core/mem.py` owns `memory.db` (schema per plan §4.1), the write
  policy, scope-inline FTS, supersession, forgetting and the aimemory migration.
  It reuses `freeda_memory._rewrite_query` (lazy import) so natural-language
  questions match stored facts.
- New `memory_tier_tools.py` exposes `remember`, `recall`, `memory_update`,
  `memory_inspect` and `forget`. The legacy `memory_add`/`memory_search` in
  `freeda_memory.py` become logged aliases that delegate to the store; the MCP
  client is kept in that file for the one-release migration path.
- `forget` previews first and only deletes when `confirm` is true, then cascades
  to the archive (`archive.forget`) so a forgotten fact's turns disappear too.
- Ranking here is a simple `match × recency × usefulness × status` score; M3's
  `retrieve.py` will replace it for the automatic pre-turn block.

## Consequence
M2 satisfies L1 (an owner-explicit preference is active and recalled), L2 (a
fact is found from a natural question with its pointer), L5 (items grouped by
kind, active only) and L7/X2 (forget cascades; secrets are redacted at rest).
`mem_sources.turn_id` points into the Phase 4 `archive.db`, which must exist
before M2 writes provenance — it does.
