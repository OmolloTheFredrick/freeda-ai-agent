# 0136: narration retention — the bridge keeps trailing narration

- Date: 2026-12-02
- Status: accepted
- Source: `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md` §3

## Question

When history rebuilds a turn's fold, when should a trailing `text` block be
dropped as the final answer?

## Finding

- `mobile_bridge._history_turn` and `_merge_journal_turn` deleted the last `text`
  block unconditionally, assuming it was the answer the reply area already shows.
  But the final answer can be carried separately (`row["content"]` in a transcript
  row, `snapshot["reply"]` in the journal); when it is, the last `text` block is
  narration and deleting it loses that narration. This is the plan's "never
  identify the answer by deleting the last arbitrary `text` block".
- The journal keeps each narration part as its own `text` block
  (`live_turn._apply_ops`), and the final answer in `reply` (`live_turn.py:180`).

## Consequence

- Drop the trailing `text` block only when its text equals the recorded answer
  (`row["content"]` / `snapshot["reply"]`); otherwise keep it as narration in the
  fold. The answer still renders exactly once in the response area.
- Guarded by four tests in `tests/test_final_answer.py`.
- **Still open:** an explicit `narration`/`response` role at the producer, and the
  mobile UI phase (its TypeScript/Expo checks need the main tree's `node_modules`,
  which this isolated worktree does not have).