# 0112: Hydration enriches a turn's blocks; it never reorders them

- Date: 2026-11-28
- Status: accepted
- Source: incident 011; the owner's "the final response is not the last message
  after a restart" report, still reproducing after the restart at 20:06

## Question

When the canonical conversation log and the backend's native transcript disagree
about one turn, which one decides the order of the turn's blocks, and which text
part is the answer? A 600 s timeout plus auto-continue makes a backend write one
turn as two native assistant messages, so `_hydrate_conversation_page` can match
the canonical row to the *continuation* segment rather than the whole turn.

## Finding

- The canonical row is right and complete: for the C5b turn
  (`~/.freeda/conversations/c-1795591061-5ea1b1.jsonl`, line 302) `content` is
  the 3678-character report and the 185 `blocks` end with it.
- Native history is split: row 343 ends "Now the docs — decision `0111`…", row
  344 starts "Committed. Now restarting the bridge…" and ends with the report.
  The row matched by text similarity is 344.
- The old merge built `detailed + existing`: the continuation's 38 blocks went
  first, so the reply sat at index 37 and the earlier half of the turn followed
  it. `_woven_items` emits text blocks in order and the desktop folds all but
  the last assistant item, so the page showed "Code verified…" as the answer and
  hid the report. Reproduced against the live log before the fix.
- Not every canonical `content` is the reply: 231 assistant rows (mostly Codex)
  store the opening narration there while the report is the last block. So the
  answer must stay "the last text block", never "`content`".

## Consequence

- `WorkspaceApi._merge_native_blocks` keeps the canonical order and adds only
  the blocks the canonical log lacks, after the native block they followed;
  blocks that precede the first anchor stay at the start. The canonical turn's
  final text block is never moved, so a continuation's trailing detail lands
  above the answer.
- `_hydrate_conversation_page` calls it; `_block_key` is a method so the merge
  and its tests share one identity rule.
- Answer selection is unchanged: the last text block is the reply. Do not
  switch to `row["content"]` without re-checking the Codex rows.
- Tests: `tests/test_hydrate_native_blocks.py` (6). Verification on 2026-11-28:
  full suite **1046 → 1052 passed**; evals **41/41** and **11/11**.
