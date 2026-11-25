# 0042: The desktop renders every turn as one fold

- Date: 2026-11-25
- Status: accepted
- Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` rev 17, Phase 3.1 (desktop client
  fold); builds on decisions 0028 and 0041

## Question

The phone renders every turn as a fold (a status line over the turn's work), but
the desktop still rendered turns as plain bubbles: `botTurn()` had only the
`Freeda + mode` header and a `.turn` container, and the recovered/adopted turn
was a collapsed `<details>` event dump beside the reply card. How should the
desktop show a turn's work while keeping the answer readable, on every turn —
live, adopted, and history?

## Finding

The desktop and the phone share one source of truth for a turn: the live journal
(`live_turn.py`) and, for history, the stored `blocks`
(`mobile_bridge._history_turn`). The phone's `TurnProgress` already turns that
into one fold whose body holds the ordered parts and whose reply bubble stays
outside the fold (`freeda-mobile/.../src/app/index.tsx`). The desktop had no
equivalent, and `workspace.py:1930` `botTurn()` built `.turn` with no fold, while
`adoptLiveTurn` (`workspace.py:1797`) appended a `<details>` progress panel plus a
reply card. Nothing about the desktop requires a different shape; only the
rendering was missing.

## Consequence

- `botTurn()` builds a `.fold` as the first child of `.turn`: a fold line
  (`.fold-line` — status dot, step label, meta, chevron) plus a `.fold-tail`, and
  a `.fold-body` that holds the work. `.turn:not(.fold-open) > .fold-body` is
  hidden, so the fold is collapsed by default and the reply bubble (a direct
  child of `.turn`) stays visible.
- Helpers `turnBody`/`turnFold`/`setFold`/`foldMetaText` route and settle the
  fold; every producer (`appendTurnItem`, `startTurn`/`finish`, `appendReasoning`,
  `toolStart`/`toolEnd`, `appendText`, compaction, the live/adopt/history render)
  writes through them. A live turn leads with the step in flight and a pulsing
  dot; a finished turn reads `Completed` (steady green) or `Failed` (red).
- History (`transcriptItemsFrag`) and the older-page merge (`loadOlderTranscript`)
  rebuild the same fold; the merge moves the continuation's `.fold-body` children
  into the destination and drops the second fold line, so a page boundary never
  shows two folds. A status item that is only the backend/model attribution line
  (`OpenCode · <model> · N tools`) is flagged so it stays the chip below the turn
  and never becomes the fold label (decision 0043).
- The adopt path paints the fold from the snapshot's ordered `blocks`
  (`adoptedBlockNode`), and a turn this window is itself driving fills the fold
  from its own events instead, so nothing is shown twice. The phone's live
  narration tail is deliberately **not** rendered on the desktop: the reply
  bubble already shows the stream, so a second copy would double it.
- Guarded by `tests/test_workspace_fold.py` (the page is a string, so the tests
  pin the structure the webview JS relies on) plus `node --check` on the script.
