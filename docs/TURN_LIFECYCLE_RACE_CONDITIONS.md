# Turn lifecycle race conditions — audit and suggested fixes

- Date: 2026-12-20
- Basis: read-only audit of `feat/turn-lifecycle-plan` at `b319035` (the persona-line
  branch tip). No code was changed; every finding cites the line as observed.
- Companions: `LIVE_TURNS_AND_CHAT_FOLDS.md` (fold plan), `TURN_FAILURE_RECOVERY_PLAN.md`
  (terminal-failure UX), decision 0239 (this audit's record).
- Scope: the shared live-turn journal (`app/freeda_app/runtime/live_turn.py`,
  `live_turn_journal.py`, `live_turn_inquiry.py`), the phone bridge
  (`app/freeda_app/bridges/mobile_bridge*.py`), the desktop workspace
  (`app/freeda_app/surfaces/wsapi_*.py`, `assets/workspace_improved_bridge.js`) and the
  Expo app (`freeda-mobile/expo-freda-mobile/src/app/index.tsx`, `src/lib/gateway.ts`).

## Method and what is already correct

Every write path was traced for check-then-act windows, cross-process ordering, lock
ordering and replay idempotency. The audit also confirmed sound behaviour that fixes
must not regress:

- Journal appends are `fcntl.flock`-serialised and `seq`-numbered under the lock
  (`live_turn_journal.py:77-106`), so two processes never interleave one record or
  duplicate a sequence number.
- The legacy snapshot is written atomically (`tempfile` + `os.replace`,
  `live_turn.py:117-129`), and `snapshot()` re-reads under the lock before closing a
  stale turn so a concurrent finish is never overwritten
  (`live_turn_inquiry.py` `snapshot`).
- The phone bridge finishes the journal *before* sending the completion frame
  (`mobile_bridge.py:313` before `:348`) — save-before-announce already holds for the
  journal. The phone reconciles a missed completion instead of resubmitting
  (`index.tsx` `reconcileTerminalTurn`, ~line 1248).
- A finish record naming a different turn is ignored when folding
  (`live_turn_journal.py` `_fold_journal`, the `owner != turn_id` guard), so a stale
  reconcile can no longer close a running turn.

## Findings, highest risk first

### R1 — Duplicate sends are not prevented: the idempotency key is dropped and the busy check is a TOCTOU

**Evidence.** The phone sends `idempotencyKey` with every chat request
(`freeda-mobile/expo-freda-mobile/src/lib/gateway.ts:581`). Nothing in the backend reads
it: `grep -rn idempotency app/freeda_app` returns no matches. Separately, `run_chat`
rejects a second send with `if TURN_LOCK.locked()` (`mobile_bridge.py:330`), but the lock
is only acquired later inside `run_turn` (`mobile_bridge.py:237`), after `await`s that
include attachment staging (`mobile_bridge_requests.py`, `asyncio.to_thread` on
`_stage_phone_files`). Two rapid sends — a double-tap, or the user retrying after a
reconnect while the first turn is in fact running — both pass the check, then serialise
on the lock and run as **two full sequential duplicate turns** instead of one rejection.

**Fix.** (a) Honour `idempotencyKey`: keep a bounded in-memory map
`key -> (turn_id, response or in-progress future)` per principal with a short TTL; a
repeat key re-attaches to the original turn's events and returns the same response, never
a new turn. (b) Close the TOCTOU regardless: acquire the principal turn lock in the
dispatch path before any `await` (or use a per-principal "turn owner" slot that is
claimed synchronously) and reject immediately when already held. The lock-free quick
paths (`_identity_reply`) must still work when a turn is running.

### R2 — PID reuse defeats stale-turn detection

**Evidence.** `_reconcile` (`live_turn.py:601-646`) treats a turn with a `driver_pid` as
alive whenever `os.kill(pid, 0)` does not raise `ProcessLookupError`. Once the driver
exits, the OS can recycle the PID for an unrelated process; the orphaned turn then reads
`active` forever. Every surface keeps adopting it ("live turn restored" without end),
cross-surface stop requests target a dead turn, and — because the timeout fallback
(`_STALE_AFTER_NO_PID`, `live_turn.py:55`) applies only when *no* pid is recorded — there
is no upper bound at all.

**Fix.** Qualify the pid with a process-creation timestamp (start time from
`/proc/<pid>/stat` on Linux, `sysctl`/`proc_pidinfo` on macOS) recorded at `begin` and
compared at reconcile; a mismatch means the pid was recycled. Independently, add a
heartbeat ceiling even for a live pid: no journal `updated_at` progress for a bounded
multiple of the streaming flush interval (with an exemption while a single tool call is
still open, since one tool can legitimately run for minutes) should mark the turn
suspect and trigger the same "checking previous work" path rather than silent adoption.

### R3 — One active turn per conversation is not enforced across surfaces

**Evidence.** Phone turns serialise per principal (`_turn_lock`,
`mobile_bridge.py:119-127`); the desktop serialises its own window. Nothing serialises a
phone turn against a desktop turn in the *same* conversation: code turns deliberately
share one session key across surfaces (`live_turn.py:58-69`, `session_for`). Two
concurrent turns then interleave in one journal. Folding survives this (records carry
their owning `turn` id and `_session_history` buckets by owner), but `snapshot()`
only ever folds the **newest** turn — the older still-running turn is invisible, cannot
be adopted or stopped from a surface, and both turns write into one working tree in code
mode, which the repository's own rules forbid (`AGENTS.md` §2: "two turns never share one
working tree").

**Fix.** Before `begin`, scan the session journal for an active turn whose driver is
alive and reject (or queue) the new send with a plain explanation of which turn is
running and where. This is the single-active-turn invariant the recovery plan already
assumes (`TURN_FAILURE_RECOVERY_PLAN.md`, "Safety and lifecycle requirements" 2) enforced
at the one place it can be authoritative: the journal itself, not per-process locks.

### R4 — Cross-surface stop is consumed on read and only noticed mid-stream

**Evidence.** `request_stop` drops a marker file; `stop_requested` **unlinks it when
observed** (`live_turn_inquiry.py:250-252`). Three consequences: (a) the driver notices
only "at its next stream event" (`mobile_bridge.py:271`, `wsapi_live.py:259`,
`assistant.py:271`) — a model stream that has stalled never delivers the stop; (b) the
API is unsafe by construction: any non-driver caller of `stop_requested` consumes the
marker before the driver sees it (today only drivers poll their own turn ids, so this is
latent, not active); (c) a turn that finishes before noticing leaves the marker file in
`~/.freeda/live/` forever — the directory accumulates `stop-<id>` files.

**Fix.** Do not unlink on read. Let the driver acknowledge with a journaled record (or
delete the marker itself after acting), sweep stop markers older than a bound, and check
the marker on a timer in the driving loop rather than only inside the stream-event
callback, so a stalled stream still aborts within seconds.

### R5 — Buffered stream events can be journaled after the finish record

**Evidence.** `event()` copies the journal registration under `_BUFFER_LOCK` and appends
*after releasing it* (`live_turn.py:420-433`); `finish()` pops the registration under the
same lock and then appends the finish record (`live_turn.py:509-518`). A flush that
fetched the registration just before the pop writes its stream records **after** the
finish line. Folding tolerates it today (status is already terminal; trailing text still
merges), but a `tool_start` landing after `finish` opens a new block post-completion, so
the step count and the fold tail can visibly change after the turn was announced
complete — exactly the class of flicker the completion ordering was meant to remove.

**Fix.** Serialise appends per turn: a per-turn write mutex (or per-turn queue) shared by
`event` and `finish` so the finish record is never overtaken; alternatively record a
`final_seq` on the finish line and have the fold ignore later records for that turn. The
first is preferable — it keeps the journal truthful rather than teaching readers to
compensate.

### R6 — Concurrent reconcilers can append duplicate finish records

**Evidence.** `snapshot()`, `session_history()` and `recover_turns()` each reconcile a
dead-driver turn and persist its end (`_persist_finish`, `live_turn.py:649-665`). The
guard against repeats — the `ended` set in `_ended_segments`/`_session_history` — is
computed from a read taken **before** the append, and no lock spans the two. The desktop
and the bridge can therefore both judge the same turn stale in the same instant and each
append a finish (the fold already anticipates "the owner and bridge both reconcile the
same terminal turn", `live_turn_journal.py` `_fold_journal` comment). Harmless to the
rendered result, but the journal grows duplicates on every crash until both parties have
read once — the original version of this bug produced 41 copies of one record.

**Fix.** Hold the journal flock across the reconcile-check-and-append inside
`_persist_finish` (re-read under the lock, append only if no finish for that turn id is
present). That makes the write idempotent across processes instead of relying on every
reader deduping.

### R7 — `begin` and `finish` write the legacy snapshot before the journal

**Evidence.** `begin()` writes the per-principal snapshot first (`live_turn.py:378`) and
the journal turn record second (`:380-388`). A crash in between leaves a legacy-active
turn with **no journal segment at all** — session-scoped readers never see it and never
reconcile it, and it blocks correct answers about what is running until the next `begin`
overwrites the document. `finish()` has the same ordering (`:505` before `:518`); that
direction is survivable because the journal turn is reconcilable through driver
staleness, but it widens the window where the phone's journal poll disagrees with the
desktop's snapshot read.

**Fix.** Journal-first ordering for both operations, treating the legacy document as a
derived mirror of the journal. A crash then strands at most a mirror the next reader can
reconcile, never the authoritative record.

### R8 — Replaying `since` records is not idempotent for tool and notice blocks

**Evidence.** `since()` returns raw journal lines (`live_turn_inquiry.py` `since`), and
the desktop seeds its cursor from the adopted snapshot (`workspace_improved_bridge.js`
`restoredLiveSeq`, lines ~1190 and ~1295). Text and reasoning application is idempotent
(`_merge_stream` drops repeats), but `_apply_ops` **always appends** a `tool_start` /
`notice` / `route` block and matches `tool_end` only to the trailing block
(`live_turn.py` `_apply_ops`). If a surface ever applies an overlapping range — reconnect
with a cursor older than the snapshot's true fold point, or two surfaces replaying the
same catch-up — tool cards duplicate. Positional `tool_end` matching can also attach a
result to the wrong card when tools overlap, even without any replay.

**Fix.** Apply by record identity, not arrival: carry each record's `seq` into the
client's applied-set (a sparse set, not only a high-water mark) and skip already-applied
seqs; match `tool_end` to `tool_start` by `call_id` (already journaled by the OpenCode
path — see `tests/test_live_turn_recovery.py` usage) with the positional match only as a
fallback for older journals.

### R9 — Mobile reconciliation matches turns by prompt text

**Evidence.** `reconcileTerminalTurn` adopts the saved completion when
`current.id !== snapshot.id` but the normalised prompt strings match
(`freeda-mobile/.../index.tsx` ~lines 1258-1261). Repeated short prompts ("yes",
"continue", the same instruction re-sent) are ambiguous: the completed reply can attach
to the wrong user message. The replacement guard — replace only text matching
`/^(APIError:|Error:|connection (closed|lost)|request failed)/i` — also means a genuine
answer that happens to begin "Error:" (a perfectly reasonable first word for, say, an
explanation of an error) is treated as a transport placeholder and can be overwritten by
a stale journal copy.

**Fix.** Make the turn id end-to-end: the bridge already knows the turn id at `begin`;
return it in the `chat.send` acceptance path (or the first event frame) so the phone's
local turn carries the server id from the start and reconciliation never needs prompt
matching. Keep prompt matching only as a fallback for turns begun before the change.

### R10 — Poll-versus-socket regression flicker on the phone

**Evidence.** The phone applies streaming socket events incrementally and also polls
`chat.live` every 1.5 s (`index.tsx` ~line 1745), merging `{...current, ...snapshot}`
with the snapshot's blocks winning when non-empty. Journal writes are buffered with a
0.35 s flush interval (`live_turn.py:51`), so the poll can return state older than the
events already rendered; the UI visibly regresses (a finished tool card reopens, the
narration tail jumps backwards) and then catches up.

**Fix.** Stamp both channels with the journal `seq`/`updated_at` they reflect (the
snapshot already carries both), and ignore a poll result whose stamp is behind the last
applied socket event. This is a client-side compare — no protocol change.

### R11 — Smaller structural notes

- `recover_turns` documents itself as "pure with respect to rows" but rewrites keys of an
  existing assistant row in place (`live_turn_journal.py` ~lines 577-581). Any caller
  caching or sharing the rows object observes a half-updated row. Copy-on-write instead.
- `_cached_fold` keys its cache on `(mtime_ns, size)` checked before and after the fold
  (`live_turn_journal.py` `_cached_fold`). Correct for an append-only file in practice;
  noted so future compaction/truncation work does not silently inherit the assumption.
- Lock ordering across the two files (journal lock vs snapshot lock) is currently safe
  only because every function releases one lock before acquiring the other
  (`finish`, `claim`). This invariant is invisible and easy to break; a short comment at
  `_locked` or a lint-level rule would preserve it.

## Suggested fix order

1. **R1** (idempotency + turn-slot claim) — the only finding that creates duplicate user
   work today; it is also the cheap half of the reconnect-duplicate problem.
2. **R3** (one active turn per conversation in the journal) — correctness invariant the
   rest of the lifecycle assumes.
3. **R2** (pid-start-time qualification + heartbeat ceiling) — unbounded wrong state, and
   it blocks every downstream adoption/stop path.
4. **R4** (stop delivery) — user-visible dead Stop button on stalled streams.
5. **R5/R6** (append ordering, idempotent persist) — small, mechanical, testable.
6. **R8/R9/R10** (replay identity, end-to-end turn ids, poll stamps) — the cross-surface
   polish that makes mobile and desktop convergent rather than eventually-consistent.
7. **R7, R11** — hardening; fold in while touching the same functions.

Each fix should land behind the existing behaviour with a regression test proving the
old path unchanged, per the repository's flag-off invariant; none of them requires a
protocol break, because the journal already carries `seq`, `turn` and per-record types.

## Verification ideas for the fixes

- R1: two concurrent `chat.send` calls with the same idempotency key produce one journal
  turn; with different keys but an overlapping send the second is rejected, not queued.
- R2: a journal turn whose recorded pid/start-time pair no longer matches the live
  process reconciles to `error` on the next snapshot.
- R3: a phone send while a desktop code turn is active in the same session is refused
  with the running turn's id; queued behaviour if queuing is chosen.
- R5/R6: a forced interleaving (event flush thread paused across `finish`) never writes
  after the finish line; two processes reconciling one stale turn append exactly one
  finish record.
- R8: replaying the same `since` range twice leaves the rendered block list unchanged.
