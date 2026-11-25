# 0046: The fold polish measures duration, counts steps, and shares one renderer

- Date: 2026-11-25
- Status: accepted
- Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` Phase 4 ("fold polish"); follows
  decisions 0042 (desktop fold) and 0045 (phone badge)

## Question

Phase 4 asks for three small things: a duration on a finished fold ("Thought for
6s"), a history event count that agrees with the live count, and one shared
reason/event renderer per platform. Which numbers and rows should each surface
use, given that live and stored turns are built from different sources?

## Finding

- The live journal already stamps `started_at` on the `turn` head and
  `finished_at` on the `finish` row (`live_turn.py:147,160`), and the legacy
  document gets the same pair (`live_turn.py:354,455`). Neither surface displayed
  them; both showed a flat `Completed`.
- A live snapshot's `blocks` include `tool`, `reasoning`, `text`, plus ephemeral
  `notice`/`route`/`brain_switch` rows (`_apply_ops`, `live_turn.py:274-322`).
  A stored history row's blocks are `tool`/`reasoning`/`text` with the final
  answer text dropped (`mobile_bridge.py:526-575`). So raw event counts differ by
  construction: live events include routes and notices, history rebuilds only
  tool start/end.
- The phone's fold meta counted `events.length`
  (`index.tsx` `TurnProgress`), which is exactly the live-vs-history mismatch.
  The desktop's `foldMetaText` already counted fold-body children (`steps`).
- Reasoning markup was duplicated three times on the desktop (the live
  `appendReasoning`, the adopted `adoptedBlockNode`, and history
  `transcriptItemsFrag`), and adopted tool blocks had their own markup separate
  from the live `toolStart`/`toolEnd` that `historyTool` already reuses.

## Consequence

- **Duration:** a finished fold leads with `Thought for Ns` (or `Nm Ss`) when the
  journal stamps are present; otherwise `Completed`. Adopted turns get it from
  `started_at`/`finished_at` (`foldActivity` → `foldElapsedMs`/`foldDuration` on
  desktop; `turnActivity` → `turnElapsedMs`/`formatDuration` on phone). The
  desktop's own turn is timed from `startTurn` to `finish`.
- **Counts:** the phone counts durable **steps** — blocks of kind `tool` or
  `reasoning`, falling back to `tool_start` events before blocks land. Route,
  notice and brain-switch rows and the answer text are not steps, so a turn reads
  the same count live and from history. The desktop already counts body rows and
  keeps doing so.
- **One renderer:** the desktop extracts `reasonCard(text, label)` and uses it
  for live, adopted and history reasoning; adopted tool blocks paint through
  `historyTool` (the live/history card); adopted notices/routes render through
  `itemNode`. The phone already had one `TurnProgress`/`foldNodes` renderer for
  live, adopted, local and history.
- **Residual:** history rows carry only a finish `ts`, not a start, so a stored
  turn still reads `Completed`; persisting `started_at` in `code_backend.append_turn`
  would let history show duration too. Deliberately left for later — it touches
  every backend's append call.