# 0105: One explicit turn status for every surface

- Date: 2026-11-28
- Status: accepted
- Source: owner report — mobile turns showed only a limited status, and it did
  not say whether a tool call, reasoning, responding or a notice was in flight

## Question

Where should a running turn's current step be decided, so the phone's own turn
and a turn watched from another surface show the same status?

## Finding

- The bridge's `forward` (`mobile_bridge.run_turn`) forwarded only
  `FORWARDED_EVENTS`, and stripped tool events to `{"name": ...}` before sending
  them. The phone therefore never received a tool's arguments or result on its
  own turn, although the journal had them.
- The phone inferred the step from the last chunk it received
  (`index.tsx` `turnActivity` / `liveProgressLabel`), so a watched turn (read via
  `chat.live` and the journal) and the phone's own turn could disagree.
- `live_turn` already journals the full event and `snapshot` folds it, so one
  derivation there can serve the live socket, the 1.5 s poll and history.

## Consequence

- `live_turn.phase_for(name, payload)` returns the explicit
  `{phase, label, detail, tool}` for a record (`thinking`, `routing`,
  `reasoning`, `responding`, `tool`, `notice`, `brain_switch`, `error`,
  `complete`, `stopped`). Tool labels and a one-line detail (a command, a file
  name, an argument) come from the tool name and its args; a result detail is
  used at `tool_end`.
- `live_turn._apply_ops` stores `phase` and `activity` on the snapshot, and both
  `finish` and the journal fold set the end phase after the progress records, so
  a finished turn never keeps its last tool's status. `begin` starts at
  `thinking`.
- `mobile_bridge.run_turn` emits one `status` frame per phase change (deduped on
  `phase`) and forwards tool args/results through `_wire_event`, capped at 2000
  characters, instead of dropping them.
- The phone reads `snapshot.activity`/`snapshot.phase` for adopted turns and
  handles the `status` event for its own, rendering `label · detail`. The old
  event-derived label stays as a fallback for turns journaled before this
  change.
- No new flag: this is additive to the event contract. Older clients ignore the
  `status` frame and the extra fields.
- Tests: `tests/test_live_turn.py::test_snapshot_publishes_an_explicit_phase`,
  `::test_a_tool_file_detail_is_just_the_file_name`,
  `::test_a_finished_session_turn_keeps_the_end_phase`;
  `tests/test_bridge_events.py` (4) pins the wire shape.
## Update (2026-11-28, owner request)

The mobile status bar shows the **label only** — "Reading a file", "Running a
command", "Searching the code", "Reasoning", "Responding". Tool arguments and
results are not printed beside it. The bridge still carries them in the
`tool_start`/`tool_end` payloads (the fold's tool rows) and in the snapshot's
`activity.detail`, but a `status` frame now carries only `phase`/`label`/`tool`,
and the phone renders only `activity.label`.

Follow-up verification (2026-11-28): focused bridge/live-turn/keep-awake **51
passed**; `npx tsc --noEmit` and `npx expo lint` exit 0; full suite **1033
passed** (my run `1033 passed in 42.93s`). The pre-existing process-tree test
flake is noted in the implementation plan.
