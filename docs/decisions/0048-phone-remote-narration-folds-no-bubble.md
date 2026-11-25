# 0048: A remote turn's narration folds on the phone too; no reply bubble while it streams

- Date: 2026-11-25
- Status: accepted
- Source: a phone screenshot of a desktop-started live turn showing the same
  text twice; follows decision 0047 (desktop narration fold)

## Question

Decision 0047 made the desktop fold in-between narration so only the final
reply stays a bubble. Watching that same turn from the phone still showed the
narration twice: once as the fold tail under the fold line, once as a reply
bubble. Which renderer is the duplicate, and what should the phone show while it
watches a turn started on another device?

## Finding

- The phone renders a turn it is *watching* (not its own) through the adopted
  block in `src/app/index.tsx`: `TurnProgress turn={adopted}` then, when
  `adoptedText && !responseShown`, a reply bubble with `adoptedText`.
- `TurnProgress` already shows the in-flight text: `narration = turn.stream ||
  turn.text`, and `liveText = active ? cleanStream(narration) : ''` renders it as
  the fold tail while the turn is active (`active = streaming || turn.status ===
  'active'`). So the fold tail and the bubble carried the same `text`.
- `adoptedText = adopted.reply || adopted.text`. The server (`live_turn.finish`)
  sets `reply` only when the turn ends; while it runs `reply` is empty, so the
  bubble fell back to the accumulating `text` — the same narration. `adopted` is
  non-null only while `status !== 'complete'`, so that bubble was always the
  premature, in-flight copy.
- The phone's *own* turn does not have this problem: its `text` events write the
  fold stream and only a `reply` event writes the answer bubble.

## Consequence

- Gate the adopted reply bubble on `adopted.status !== 'active'`. While the turn
  streams, the fold is the only place the narration appears (the tail when
  collapsed, the body's Response block when open), replaced in place as it
  streams — the phone mirrors the desktop fold (0047).
- A stopped or errored turn is no longer streaming its fold tail, so its partial
  text still stands in as the bubble (with the error bubble). A completed turn
  arrives as history: `status === 'complete'` reloads the transcript and clears
  `liveRecovery`, so the reply bubble and its fold come from history.
- `tests/test_mobile_live_turn.py` pins the guard and the fold-tail rule.
