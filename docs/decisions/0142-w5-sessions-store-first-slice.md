# 0142: W5 task 1, first slice — the unified sessions store

- Date: 2026-12-03
- Status: accepted
- Source: master plan W5 task 1 (`FREEDA_MASTER_DEVELOPMENT_PLAN.md:509-513`);
  SD §22 session-table VERIFY (`FREEDA_SELF_DEVELOPMENT_PLAN.md:217`); decision 0141

## Question

What is the smallest safe first slice of W5 task 1 (the unified `sessions`
table), and how is it gated so today's behaviour is unchanged?

## Finding

- New module `freeda_core/sessions_store.py`: one `sessions` table per principal
  at `<home>/principals/<pid>/sessions.db` (`store_path`), the same
  per-principal layout `freeda_core/archive.py` already uses.
- Schema: `id`, `principal`, `kind`, `visibility`, `parent`, `project`,
  `updated`, `record`. The indexed columns are derived from the record on write;
  the **full record** is stored as JSON, so every Phase 3 field (Spec §10.1:
  kind, visibility, principal, parent, project, segments, active_segment,
  summary, compactions, pinned, handover) and every W5 extra (`state`,
  `last_turn`, `thread`, `entities`) is kept without widening the schema.
- Accessors: `put`, `put_many`, `get`, `all`, `count`, `delete`, `normalize`;
  `_connect` and `_migrate` mirror `archive.py` (executescript + idempotent
  column hook).
- Gate: `enabled()` reads `FREEDA_SESSIONS_V2` and is **off by default**.
- **No reader is wired yet.** Nothing outside `tests/test_sessions_store.py`
  imports the store, so the flag-off path is byte-identical to before this
  slice.

## Consequence

- The table exists for the remaining W5 task-1 slices, in order:
  (a) a read-through importer for `sessions.json` / `code_sessions.json`;
  (b) dual-write at the writers listed in decision 0141;
  (c) switch `freeda_sessions`, `code_backend` and `workspace` readers behind
  `FREEDA_SESSIONS_V2`; (d) a reversible migration (dry run, backup, counts),
  which then unblocks code-mode C5c/C5d (decision 0131).
- `parent` stays inert (decision 0141); the store only carries it until W5
  task 2 defines the hierarchy.
- Acceptance for this slice: `tests/test_sessions_store.py` (8) green; the full
  suite unchanged apart from the added tests.