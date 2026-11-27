# 0092: an interrupted code turn is recovered from the live journal

- Date: 2026-11-28
- Status: accepted
- Source: owner — "the last turns unto where I interrupted are not here after
  restart"; incident 005, whose third root cause was "an interrupted turn is not
  reconciled on restart".

## Question
A code turn writes its user row before it runs but its assistant row only when it
succeeds, so a turn that is stopped, errors, or is cut by an in-place restart
leaves the prompt with nothing under it — no reply, no thoughts, no tool calls.
How do we keep those turns (with the calls, responses and events they streamed)
in history, for the past and from now on?

## Finding
- `freeda_core/coding_agents/opencode.py:216` appends the user row before the
  stream; `:387` appends the assistant row only after the stream completes. An
  interrupt (a re-raised `asyncio.CancelledError`), a failure, or an in-place
  restart (`os.execv`) skips `:387`. The Codex and Copilot adapters append the
  same way (`codex_agent.py:630`, `copilot_agent.py:463`).
- The canonical log `~/.freeda/conversations/<conversation>.jsonl`
  (`code_backend.append_turn`/`read_turns`, `:698`/`:737`) is where both surfaces
  rebuild the fold from: the desktop via `WorkspaceApi._open_conversation` ->
  `_conversation_page`, and the phone via `mobile_bridge.chat_history` ->
  `_history_turn`. A prompt with no assistant row renders no calls, no reply and
  no events. This is incident 005 (`docs/INCIDENTS.md`).
- The per-session live journal `~/.freeda/live/<principal>/<session>.jsonl`
  (`live_turn.begin`/`event`/`finish`) *does* keep the turn — its ordered
  `blocks` (`text`/`reasoning`/`tool`/`notice`), its `reply` and its `finish`
  row. `WorkspaceApi.finish_live_turns_for_restart` and
  `live_turn.finish_all_local` close the turn before the re-exec, so the journal
  is complete the moment the log is not.
- A finished turn whose driver process is gone is already reconciled to
  `stopped` on read by `live_turn._reconcile` (same-pid restart or a dead pid).

## Consequence
- Add `live_turn.recover_turns(principal, session, rows)`. It splits the session
  journal into one slice per `turn` row, folds each (reconciling an orphan to
  `stopped` first and persisting that `finish`, so every reader agrees), and
  inserts a synthetic assistant row after the user row the log left bare: blocks
  translated to the log's `type` shape, the reply (or, on a stop, the last
  streamed text block) as `content`, and a `Stopped`/`Failed` event row for a
  turn that did not complete. It is pure with respect to `rows`; the journal is
  the only file written, and only to record a stale turn's end once.
- Route every history read through it: `WorkspaceApi._recover_lost_turn` (used by
  `_open_conversation` and the previous-page path) and `mobile_bridge.chat_history`
  in code mode. Turns already lost are backfilled on the next read; new turns are
  recovered from now on.
- No new flag. This is a read-side repair of a defect (incident 005), not a
  phase, in line with 22.14–22.16. It is inert wherever the journal is empty, so
  the legacy path is unchanged.
- Tests: `tests/test_live_turn_recovery.py` (9 tests) cover a finished turn
  missing from the log, no duplication of a logged turn, an orphan reconciled and
  persisted as `stopped`, an in-flight turn skipped, alignment to the last user
  row, the streamed-text fallback, and the workspace and phone routes.
