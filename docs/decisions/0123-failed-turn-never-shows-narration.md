# 0123: a failed or stopped turn never shows its narration as the answer

- Date: 2026-11-29
- Status: confirmed
- Source: owner report that after a timeout/restart the last turn came back
  showing "The bridge needs its token..." or "Now I'll edit..." instead of a
  complete response; the same regression had been patched more than once.

## Question

After a turn is cut by a timeout, a stop or a restart, what should the
transcript show at the last turn, and when may a restart run?

## Finding

- The journal keeps every streamed part, but only a completed turn records a
  `reply` (`assistant.ask` passes it in `assistant.py`; `live_turn.finish`
  stores it). A timed-out turn is `status="error"` with `reply=""`.
- `live_turn._row_from_turn` used the *last text block* as `content` whenever
  `reply` was empty, for every status. On the real owner journal (turn
  `1ac41a32…`, 2026-11-29) that block was
  "The bridge needs its token; I'll read it in-process..." — narration — so the
  reopened turn presented it as the answer.
- `workspace.updateAdoptedLive` drew `snapshot.reply || snapshot.stream`, so the
  live adopted bubble did the same for `error`/`stopped` snapshots before the
  error line was appended.
- `_woven_items` promotes the last text block in a canonical row to the answer
  bubble, so keeping narration in a failed row's `blocks` re-created the bug on
  the next read, not just in the live view.
- `WorkspaceApi.finish_live_turns_for_restart` waited only on `_active` and the
  window's own journal id. The orb and other in-process surfaces use
  `assistant.Z.b` without setting either, so a restart could still cut their
  turn (`workspace.py:7263` before this change).

## Consequence

- `live_turn.turn_answer` is the one definition of a turn's answer: the
  recorded `reply`, else (only for `status="complete"`) the last text block.
  A failed or stopped turn returns `""`.
- `_row_from_turn` drops text blocks from a failed/stopped row and keeps its
  tools, reasoning and a `Failed`/`Stopped` event; `content` becomes the error
  (or "Turn stopped"/"The turn failed"). Narration stays only in the live
  journal, never in the answer position.
- A completed turn now records its last text block as `reply` when the caller
  passed none, in both the snapshot and the journal (`live_turn.finish`).
- `updateAdoptedLive` uses `stream` only while a turn is running or completed;
  for `error`/`stopped` it draws no bubble, and the error/next-steps card is the
  end of the turn.
- `chat_history` keeps a failure row that has a fold even when its answer text
  is empty, so the phone does not drop the turn.
- `finish_live_turns_for_restart` waits on `_restart_busy()` —
  `_live_turn_busy()` or `assistant.Z.b` — so an orb/in-process turn finishes
  before the re-exec too.
- Scope is display and restart waiting; there is no new flag and no change to
  the flag-off paths (the recovery card still ships behind
  `FREEDA_TURN_RECOVERY_UI`).