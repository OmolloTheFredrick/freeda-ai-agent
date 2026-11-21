# 0008: Archive store, redaction and cascade forgetting (Phase 4)

- Date: 2026-11-22
- Status: accepted
- Source: spec v3 §11 / plan §4.1, §6 (Phase 4)

## Question
Where does the searchable archive live, how is it kept idempotent and safe to
re-ingest, how are secrets stripped before storage, and what exactly does
"forget X" delete?

## Decision
- **One SQLite file per principal.** `freeda_core/archive.py` stores every turn
  at `<home>/principals/<pid>/archive.db` (owner → `principals/owner/archive.db`).
  A per-principal file means a guest query cannot reach owner rows at all; within
  one file, `scope` (the principal's `memory_scopes`, via `access`) and `tainted`
  are applied **inside** the SQL, not filtered afterwards.
- **A single writer, idempotent on `(session, segment, seq)`.** `ingest_turn`
  redacts, then inserts; a unique index on `(session, segment, seq)` plus
  `INSERT`/`UPDATE`-by-key makes ingestion idempotent and re-ingest updates the
  stored redaction in place. FTS5 is an external-content index kept in sync by
  triggers, so blanking a forgotten turn also removes it from search.
  `FREEDA_ARCHIVE=0` disables ingestion.
- **Journal-aware, never editing transcripts.** `ingest_pyclaw` reads
  `record["message"]["role"|"content"]`, skips every non-`message` record and
  skips `*.jsonl.<ts>.bak`. `ingest_code` reads the flat code-mode log through
  `code_backend.read_turns`. Sequence numbers continue across segments: the
  caller passes a `base` so `seq` never resets (spec §20.5).
- **Redaction in one file with an allowlist.** `freeda_core/redact.py` applies
  ordered patterns (provider keys, bot tokens, auth headers, `KEY=VALUE` env
  lines, private-key blocks, Jira credentials, and 32+ char high-entropy blobs
  beside a trigger word) and replaces each with `[REDACTED:<class>]`. Hashes,
  git SHAs and UUIDs are allowlisted so ordinary content is not mangled; the
  high-entropy rule requires digits, two character classes and ≥4.2 bits/char
  entropy, and skips paths and snake_case identifiers. A live scan of the
  owner's real transcripts dropped from 7,183 to 155 hits while keeping
  base64/JWT-like tokens. `scan_transcripts()` reports counts and locations
  only, never values.
- **Cascade forgetting by id/count.** `archive.forget(confirm=True)` marks the
  located turns deleted and blanks their content (the row is kept so sequence
  numbers and provenance stay valid), marks every summary reached through the
  `sources` table stale, rebuilds FTS, and deletes matching aimemory rows.
  `freeda_core/audit.py` writes `audit.jsonl`, recording ids and counts only.
  Raw JSONL transcripts are untouched; an optional owner-CLI segment rewrite is
  left for the follow-up noted in the spec.
- **CLI.** `python -m freeda_core.archive {scan,ingest,forget}` exposes the
  one-time scan and the owner forget path without a running Freeda.

## Consequence
Phase 4 acceptance holds: a planted fake key is absent from rows and FTS; a
forget blanks the turn, marks its summary stale and writes an audit record by
id; a guest-principal archive returns zero owner rows; redaction has positive
and negative tests. Phase 5 writes `summaries`/`sources` via `add_summary` and
`session_recall` upgrades summary-first recall without an interface change.
