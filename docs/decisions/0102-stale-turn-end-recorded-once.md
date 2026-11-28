# 0102: A stale turn's end is recorded once, and the fold keeps its text parts

- Date: 2026-11-28
- Status: accepted
- Source: incident 010 follow-up; resolves the open UNKNOWN at the end of 0101

## Question

Does a stale-turn reconcile append a `finish` to the journal once or on every
history read? And does `live_turn._fold_journal` merge a turn's distinct
assistant text parts into one run-on block?

## Finding

- `_persist_finish` appends a `finish` at the journal's **tail**, but
  `_split_turns` (`live_turn.py`) groups records by position, so that record never
  lands in the segment of the turn it names. Folding the turn therefore still read
  `active`; `recover_turns` reconciled it stale and appended **another** `finish`
  on every call. Measured on
  `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl` on 2026-11-28: six abandoned
  turns (`bf08ae1a`, `3177ff58`, `f8b1680f`, `e1498a83`, `9969a166`,
  `39b8337e`) held **41** `finish` records each; every other turn held one. These
  are the foreign `finish` records that incident 010 symptom 1 folded onto the
  running turn.
- `_fold_journal` does **not** merge distinct assistant text parts into one block.
  Folding the fan turn `e186228a` from the same journal yields 26 `text` blocks and
  `stream` set to the final answer ("Done. Both new apps are..."). The parts are
  separated by `reasoning`/`tool` records, so `_apply_ops` opens a new block at
  each, and the last text block is the reply. The run-on narration in the desktop
  screenshot (`IMG_0959`) is therefore not produced by the live fold.
- The desktop history renderer `WorkspaceApi._opencode_history_rows` concatenates
  consecutive assistant text parts with `+=` (`append_block`) and no separator, so
  "laid out." and "Now let me look" become "laid out.Now let me look". That path
  feeds `_hydrate_conversation_page`, which enriches a canonical row's `blocks`
  from the native transcript.

## Consequence

- `recover_turns` builds the set of turn ids that already carry a `finish`
  anywhere in the journal and calls `_persist_finish` only for a stale turn whose
  id is not in it, so each end is recorded once. The per-turn filter from 0101
  stays as the protection that keeps a foreign `finish` off a running turn.
- Test: `test_a_stale_turns_end_is_recorded_once_not_once_per_read` in
  `tests/test_live_turn_recovery.py`. Three `recover_turns` reads over a copy of
  the journal leave its 388 `finish` records unchanged (41 for each abandoned
  turn).
- The `_opencode_history_rows.append_block` run-on is left as an **open item**:
  changing the merge also changes how `_hydrate_conversation_page` matches native
  blocks to the canonical log by exact text, so it needs its own test.

Verification on 2026-11-28: `tests/test_live_turn_recovery.py` **13 passed** (53
across the three live-turn test files); full suite **1015 passed**
(1014 + the new test); evals **41/41** and **11/11**. Commit `3da3519`.