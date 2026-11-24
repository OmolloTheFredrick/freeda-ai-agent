# 0030: One memory store — facts live in archive.db

- Date: 2026-11-24
- Status: accepted
- Source: base-plan Phase 6, spec §13.4 ("build brief, amended after phases 0 to 5")

## Question
The memory-tiers track (M0–M7) shipped a long-term store as a **separate
`memory.db`** per principal (`freeda_core/mem.py`: `mem`, `mem_fts`,
`mem_sources`, `mem_events`). The Phase 6 brief §13.4 says the opposite — "one
store, no second database … the memory-tiers `mem` table is this table, not a
new `memory.db` … keep the name `facts`". Which wins for Phase 6?

## Finding
- §13.4 is the later, more specific instruction and its first bullet is
  unambiguous: the long-term store is the `facts` table of `archive.db`.
- The rest of the brief (typed items, FTS, `fact_events`, supersession, inbox
  via approvals, active-only retrieval, cascade-forget, audit) was already built
  under M2/M4 — just in the wrong database. So Phase 6 is a **reconciliation**,
  not greenfield.
- Two shipped behaviours directly contradicted §13.4 and were changed:
  - retrieval injected *proposed* items labelled "proposed, unverified"
    (decision `0015`); §13.4 says only `active` facts may reach any prompt;
  - forgetting a source turn did not touch the facts derived from it.

## Decision
Run the brief literally: **`archive.db` is the one store.**
- Renamed the store tables: `mem`→`facts`, `mem_fts`→`facts_fts`,
  `mem_events`→`fact_events`; provenance now lives in the shared `sources`
  table with `derived_kind='fact'` (`sources` gained a `note` column, added by
  an idempotent `ALTER` for existing databases). `freeda_core/archive.py` owns
  the schema; `freeda_core/mem.py` is the only writer/reader of it.
- `mem.mem_path()` is now `archive.archive_path()`; the module's write lock is
  `archive.WRITE_LOCK`. A pre-existing `memory.db` is folded in **once**,
  idempotently, on first use (keys preserved), so nothing is lost.
- Retrieval is **active-only** (`retrieve.candidates` passes
  `statuses=("active",)`). A proposed/rejected/stale/superseded fact never
  appears in a prompt. This supersedes the "show proposals, labelled" behaviour
  of decision `0015`.
- `archive.forget` marks the facts whose `sources.turn_id` is a forgotten turn
  `status='stale'` and reports them (`result["facts"]`, audit `facts`/`fact_ids`).
- Accepting an inbox proposal promotes a durable fact (`kind` in
  `fact|preference|lesson`) into `master.md` (or `contacts.md`) via
  `memory_files.write_entry` with a `fact:<id>` source pointer. A **tainted**
  fact is queued as a pending proposal instead and is never auto-promoted.
- Out of scope, as the brief says: embeddings, decay/merge, intents/triggers,
  skill linking (memory-tiers M5–M7 keep running on the unified store).

## Consequence
There is one database per principal. `memory.db` is no longer created; a legacy
one is read once and left in place. Fact→prompt behaviour is now strictly "only
what the owner has accepted". The store, FTS, provenance, cascade-forget, inbox
promotion and the §13.4 acceptance tests are covered by `tests/test_facts.py`
(plus updated `test_retrieve.py` and `test_inbox.py`) and the §13.4 eval case in
`scripts/eval_memory.py`. Live extraction now ingests the finished transcript at
the turn boundary and records the real archive `turn_id` on every fact's
`sources` row (the `note` is a secondary label only), so a live "forget X"
cascades to its facts exactly as an explicit source turn does.
