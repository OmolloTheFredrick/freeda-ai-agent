# 0146: One Thought-process step count from the journal fold, answer included

- Date: 2026-12-04
- Status: accepted
- Source: owner report — after a restart the same finished turn showed **25**
  steps on the desktop and **27** on the phone. This re-establishes the
  approach decision 0146 first took on the desktop (that record was reverted in
  commit `1a42850`) and extends it to the phone so the two surfaces agree.

## Question

The desktop and the phone showed different "Thought process · N steps" counts
for the same finished turn. They read *different block sets*: the phone folds
the live journal, the desktop renders the persisted conversation. The journal
keeps `route`/`notice` blocks the conversation log drops, and the final answer
text is a block in the journal but the reply bubble in the conversation. Which
one is the step count, and where does it live?

## Finding

- The two surfaces were counting from different sources, so aligning the
  counting *rule* alone (decision 0145) could not make them equal:
  - **Phone = 27**: the journal fold's non-tool blocks, minus the answer text
    (the answer was treated as the in-flight stream).
  - **Desktop = 25**: the persisted conversation's blocks, which do not carry
    the 1 `route` + 2 `notice` blocks the journal recorded, and which do count
    the answer text.
- The journal's own fold is the richer, Freeda-native source. A finished turn's
  block list already contains reasoning, narration, `route`, `notice`, `model`,
  `session` and the final answer text, in order.

## Consequence

- There is now **one canonical count**, computed once in Python:
  `live_turn.fold_step_count(blocks)` — every non-tool block, with the final
  answer text counted as a step and empty reasoning/text/narration skipped.
- The snapshot carries it as `step_count` (`live_turn.snapshot` /
  `_fold_journal`), so both surfaces read the same number:
  - the phone renders `turn.step_count` for the Thought-process count;
  - the desktop reconciles the finished turn from `live_turn_snapshot` on
    finish (`liveIdle`, `done`) **and** on load, so a restart does not fall back
    to the smaller conversation block count.
- The visible foldable rows can be fewer than the headline number: the answer
  text is a step but is drawn in the response bubble, on both surfaces. This is
  intended, not a mismatch.
- Files: `live_turn.py`, `workspace-improved.py`, mobile
  `src/app/index.tsx` and `src/lib/gateway.ts`;
  `tests/test_live_turn.py`, `tests/test_workspace_improved.py`.
- Supersedes the desktop-only decision 0146 that was reverted in `1a42850`.
