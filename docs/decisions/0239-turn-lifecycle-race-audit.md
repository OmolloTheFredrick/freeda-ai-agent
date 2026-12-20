# 0239 — Turn-lifecycle race audit: eleven races catalogued, fixes sequenced

- Question: which race conditions exist in the shared live-turn lifecycle (journal,
  bridge, desktop, phone), and in what order should they be fixed?
- Date: 2026-12-20
- Phase/track: live turns and folds (documentation-only audit on
  `feat/turn-lifecycle-plan` at `b319035`)
- Status: confirmed

## Finding

A read-only audit of `live_turn.py`, `live_turn_journal.py`, `live_turn_inquiry.py`,
`mobile_bridge*.py`, `wsapi_*.py`, `workspace_improved_bridge.js` and the Expo app found
eleven races, documented with per-line evidence in
`docs/TURN_LIFECYCLE_RACE_CONDITIONS.md`. The load-bearing ones:

1. **R1** — the phone sends `idempotencyKey` (`gateway.ts:581`) but no backend code reads
   it (grep over `app/freeda_app` empty), and `run_chat`'s busy check
   (`mobile_bridge.py:330`) is separated from the lock acquisition (`:237`) by awaited
   attachment staging — a double-tap or reconnect retry runs as two full duplicate turns.
2. **R2** — `_reconcile` (`live_turn.py:601-646`) trusts a bare `driver_pid`; OS pid
   recycling makes an orphaned turn read `active` forever, since the inactivity fallback
   only applies when no pid is recorded.
3. **R3** — one active turn per conversation is enforced per process (phone lock, desktop
   window) but not across surfaces sharing one session journal, so a phone and a desktop
   code turn can interleave in one working tree, which the repository rules forbid.

The audit also confirmed sound behaviour the fixes must not regress: flock-serialised
seq-numbered appends, atomic snapshot writes, save-before-announce ordering in the phone
bridge (`mobile_bridge.py:313` before `:348`), and the per-turn owner filter in the fold.

## Consequence for the plan

- `TURN_LIFECYCLE_RACE_CONDITIONS.md` owns the catalogue and the fix order:
  R1 → R3 → R2 → R4 → R5/R6 → R8/R9/R10 → R7/R11. No code was written; each fix lands
  with a regression test proving the flag-off path unchanged, per the root invariants.
- No protocol break is needed: the journal already carries `seq`, `turn` and per-record
  types, so every fix is backward compatible.
