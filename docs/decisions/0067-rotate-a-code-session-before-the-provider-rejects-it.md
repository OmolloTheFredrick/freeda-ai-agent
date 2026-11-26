# 0067: Rotate a code session before the provider rejects it as too large

- Date: 2026-11-27
- Status: accepted
- Source: incident `docs/INCIDENTS.md` 006 and decision 0066. Builds on the 413
  recovery and resolves the "size trigger beside the 25-turn trigger" open item.

## Question

The 413 recovery in decision 0066 only runs after OpenCode has spent minutes
compacting the oversized session and the provider has rejected the replay. Can a
code turn avoid the stall entirely — rotate before the replay is sent — and can a
session already rejected never be retried?

## Finding

- The rejected session `ses_e8b4d0082ffeNO4a9aY7EXoo5X` holds 669 stored messages
  totalling 18,630,677 bytes, measured read-only from OpenCode's store with
  `select coalesce(sum(length(data)),0) from session_message where session_id=?`.
  The same query returns 667 bytes for the current small session, so stored size
  is a precise, cheap signal (`code_backend.native_session_bytes`).
- The existing turn guard (`OPENCODE_SESSION_TURNS`, default 25) did not prevent
  the incident: a session can reach the cap through large tool outputs well
  before 25 Freeda turns. The cap is a request size, not a turn count.
- OpenCode's `session_message.data` column is an implementation detail of the
  installed version (2.3.2). The reader is therefore best-effort: a failure, an
  unknown table, or a backend other than OpenCode returns -1 and the caller skips
  the check rather than guess.
- A rejected session can never be replayed, so retrying it is always wasted work;
  remembering its id in the conversation registry makes the next turn skip the
  replay deterministically.

## Consequence

- `code_backend.mark_oversized` / `is_oversized` remember the most recent five
  rejected ids per conversation/backend, and the adapter marks a session when
  `agent.opencode_request_too_large` fires.
- Before a stored session is replayed, the adapter starts fresh (seeded with the
  compact hand-over, as the existing rotation does) when the session is known
  rejected or its stored bytes reach `FREEDA_OPENCODE_SESSION_MAX_BYTES`
  (default 3,500,000; 0 disables the byte check).
- No new feature flag: this extends the same recovery, default on, with an env
  override to disable the byte pre-check.
- Tests: `tests/test_opencode_session_size_guard.py`.

## Open

- The 3.5 MB threshold leaves headroom for the system prompt and tools under the
  4 MB cap; the exact request-body overhead is not measured per provider.
- A fresh session is seeded with the compact hand-over and the capped replay
  (6,000 chars), not a model-written summary. A structured compaction of the old
  session is still the on-demand path; this guard does not schedule one.