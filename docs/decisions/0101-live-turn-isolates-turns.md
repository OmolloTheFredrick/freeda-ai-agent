# 0101: A live turn folds only its own journal records and pairs a recovered answer to its prompt

- Date: 2026-11-28
- Status: accepted
- Source: incident 010

## Question

Why did the phone show a desktop code turn as complete while the desktop was still
running, and why did a recovered final reply show under the wrong prompt instead
of at the end of its own completed turn?

## Finding

One journal file holds every turn of a conversation in arrival order. Two folds
treated it as if it belonged to a single turn:

- `live_turn._fold_journal` applied **every** record after the newest `turn` row
  without checking which turn it named. A stale-turn reconcile appends a `finish`
  for an *old* turn (`_persist_finish`) while the current turn streams; folding
  that record onto the running turn set its `status` to `complete` and hid its
  reply. `live_turn.snapshot` reads this fold, so the phone (`chat.live`) read the
  running turn as complete (incident 010, symptom 1).
- `live_turn.recover_turns` paired folded turns with the log's user rows from the
  **end** of both lists (`folded[-take:]`, `user_positions[-take:]`), assuming the
  counts matched. A user row the journal never saw (another surface, an
  interrupted upload, an older release) shifted the pairing, so a recovered
  answer was attached to the next prompt — it read as a finished turn in the
  middle of the conversation, not the last message of its own (symptom 2).

## Consequence

- `_fold_journal` reads the segment's turn id and skips any record whose `turn`
  names a different turn; records with no `turn` (legacy) still apply.
- `recover_turns` walks the folded turns in order and pairs each with the next
  unclaimed user row whose text contains that turn's prompt; no match → skip
  rather than attach to a stranger's prompt, and `seg_end` follows the matched
  cursor.
- Tests in `tests/test_live_turn_recovery.py` pin both: another turn's `finish`
  neither ends nor hides a running/finished turn, and an extra unmatched user row
  does not shift the recovered answer.

Verification on 2026-11-28: focused file 12 passed; full suite 1011 -> 1014
(commit `2e39117`).
The desktop's run-on narration bubble (`_apply_ops` merging distinct text parts)
is left as an open UNKNOWN in incident 010, not claimed as fixed here.