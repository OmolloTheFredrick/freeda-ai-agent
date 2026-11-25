# 0059: A restart queues for the running turn; the live view is not drawn twice

- Date: 2026-11-26
- Status: accepted
- Source: the owner reported that a workspace restart lost the running turn's
  reasoning, tool and event rows (and its reply), and that "Refresh live turn"
  during a local run rendered the same turn twice

## Question

Two faults in the live-turn surfaces. (1) An in-place restart cut the running
turn mid-stream: the reply never reached the conversation log, and the run's
reasoning/tool/event rows — which lived only in the streamed DOM — vanished, so
the turn came back blank. (2) Refreshing the live turn while this window was
already streaming the same run drew a second Freeda row with a copy of every
part.

## Finding

- `freeda_core/coding_agents/opencode.py` logs the user turn when it starts
  (`append_turn(conv, "opencode", "user", ...)`) but the assistant turn only when
  it ends (`append_turn(conv, "opencode", "assistant", ...)`). A turn cut before
  that end leaves a user row with no reply, and the transcript is rebuilt on load
  from `code_backend.read_turns`, so the streamed parts are not restored.
- `inplace_restart` re-execs after a fixed `delay`, running
  `before_restart` (`workspace.WorkspaceApi.finish_live_turns_for_restart`) just
  before the exec. It closed the turn but did not wait, so the running turn was
  cut (decision 0058 relied on closing it; closing alone still loses the turn).
- `refreshLiveTurn` adopted the snapshot whenever it was active
  (`workspace.py`), while `liveTurn` already held the same run's row, so the
  stream and the adopted view both drew it.

## Decision

1. `finish_live_turns_for_restart` first **waits** for this window's turn to
   finish — polling every `_RESTART_POLL` seconds, capped by `RESTART_MAX_WAIT`
   (`FREEDA_WORKSPACE_RESTART_MAX_WAIT`, default 1800 s) — so the reply is logged
   and the transcript is complete. A genuinely stuck turn is waited out to the
   cap, then closed `stopped` with the neutral "the workspace restarted" note;
   `live_turn` still reconciles a turn whose driver has gone.
2. `refreshLiveTurn` does not adopt a snapshot while `liveTurn` is rendering the
   same run, so the live stream and the adopted view cannot both draw it.

## Consequence

- Tests: `tests/test_live_turn.py` gains the wait case (a turn that ends during
  the wait is left `complete`, not rewritten) and the capped case (a stuck turn
  is closed `stopped` with the note). Suite 782 → **783 passed**; evals 41/41 and
  11/11; `ruff` clean.
- §0.6's "queue the restart if it would cut a streaming turn" is now met by
  waiting, not by cutting.
- `before_restart` runs in the outgoing image, so the wait applies to the restart
  **after** the one that loads it. The loading restart still ran the old hook, so
  it was performed by a detached waiter that let the running turn end and be
  logged before sending the SIGHUP.
- The double-render guard is UI-only (the workspace has no JS test harness); it
  is reviewed against `liveTurn`/`adoptLiveTurn` rather than unit-tested.
