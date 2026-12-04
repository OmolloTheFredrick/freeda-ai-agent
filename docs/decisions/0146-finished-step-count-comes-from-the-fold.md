# 0146: A finished turn's step count comes from the journal fold

- Date: 2026-12-04
- Status: accepted
- Source: owner report — after decision 0145 the desktop still showed fewer
  Thought-process steps than mobile for the same turn.

## Question

After applying mobile's rule to the desktop's live nodes (decision 0145), why
did the counts still differ, and what makes them equal?

## Finding

- The live-node rule matches the fold to **within 1** for ordinary turns: the
  fold counts the **final answer text** as a `text` block, while the desktop
  renders it as the response bubble and does not add a Thought node for it.
  Verified on `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl`:
  `8a1a973a…` fold 36 vs live 35; `b3f156a9…` 23 vs 22; `abe3e7b0…` 61 vs 60.
- Some turns differ by more: the fold can hold **more reasoning blocks than the
  live stream emitted** (e.g. `1e1fe0c9…`: fold reasoning 13 vs 10 raw
  `reasoning` records), because a timeout resume or retry re-folds blocks.
- A count derived from the live DOM therefore cannot guarantee parity.

## Consequence

- The journal fold is the single source of truth for the **finished** count.
  On finish (`liveIdle` and the `done` event, before the turn handle is
  cleared), the desktop calls `live_turn_snapshot()` and sets
  `Thought process · N` from `countFoldSteps(blocks)` — the same rule mobile
  uses (non-tool; skip empty reasoning/text).
- This makes the finished number identical to mobile by construction, including
  the answer text and any resume/retry blocks. The live DOM estimate still
  drives the count while the turn streams.
- Files: `workspace-improved.py` (`_BRIDGE_JS`),
  `tests/test_workspace_improved.py`. Decision 0145's live rule stays; this
  corrects the final number to the fold.