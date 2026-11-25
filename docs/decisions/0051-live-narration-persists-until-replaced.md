# 0051: The live narration stays on screen until the next part replaces it

- Date: 2026-11-25
- Status: accepted
- Source: a live turn whose in-place narration appeared for a few milliseconds
  and then vanished as the model moved on to a tool; follows decisions 0047-0050

## Question

During a live turn, a narration part was shown in place and then disappeared
almost immediately instead of staying until the next narration replaced it. Why
did it vanish, and how should each surface keep it on screen?

## Finding

The narration disappeared at the moment a tool or thought followed the text:

- **Server (`live_turn._fold_journal`).** `stream` was the *trailing* block only
  when that block was text. A `tool_start` opens a tool block (and the 0.35s
  buffer means the text and the tool can land in one flush), so `stream` became
  `""` the instant a tool began -- the surface lost the narration it was showing.
- **Desktop own turn (OpenCode live transcript, `workspace.py`).** `liveFoldText`
  was called from `liveToolStart`, `liveReasonStart`, `liveItem` and
  `liveCompaction` start, folding the bubble into the collapsed body on every
  boundary.
- **Desktop own turn (pyclaw, `FreedaBridge.onEvent` / `appendText`).** `toolStart`,
  `appendReasoning`, `codeCompaction` and the notice handler called
  `foldTextPart()` on the boundary.
- **Phone own turn (`index.tsx`).** `step()` cleared `localStreamRef` on every
  tool/thought/notice, so the fold tail blanked.

## Consequence

While a turn is active, a surface shows the latest narration part and keeps it
across any tool or thought; it is replaced only when the next text part arrives,
and folds then. When the turn stops, the last text remains the answer (the
reply) and earlier narration is folded and hidden -- unchanged.

- **`live_turn._fold_journal`:** `stream` is the last text block, not the
  trailing one.
- **Desktop adopted (`paintAdoptedProgress`):** skip the last *text* block (the
  bubble's part), however many tool/thought blocks follow it.
- **Desktop own live (`liveFoldText`):** called only from `liveTextStart`; a
  thought, tool, notice or compaction no longer folds the narration.
- **Desktop own pyclaw:** a boundary sets `curTextDone`; the next `appendText`
  folds the previous part, so the bubble is replaced in place.
- **Phone local turn:** `step()` no longer clears `localStreamRef`; the text
  branch resets its merge base when the trailing block is not text.

Residual: the folded narration is appended to the fold body after any tool that
followed it, so an expanded fold can show a narration row below the tool it
preceded. The fold is collapsed by default, so this is not visible in the live
view; a later change can anchor the fold row to its original position.
