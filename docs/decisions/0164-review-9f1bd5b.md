# 0164: Review of 9f1bd5b (desktop turn completion from the journal)

- Date: 2026-12-06
- Status: accepted — the code change is sound; three documentation defects to fix
  before the branches merge. Code fixes are optional (one minor robustness nit).
- Source: owner asked to review `9f1bd5b`

## Question
Does `9f1bd5b fix(workspace): reconcile turn completion from journal` work, and
does it follow the repo's documentation rules?

## Finding
The change is real and coherent. On `feat/unified-ui-ux-improvements` (not on the
career branches), it makes the improved workspace treat a raw OpenCode idle as
"Finishing…", check the session-scoped `live_turn_snapshot`, restore the saved
final reply (or the last text block), and close only on a terminal status; the
explicit `done` path reconciles the same way. Prompt/time matching
(`snapshotMatchesCurrentTurn`) rejects stale snapshots. Two new tests pin it.

**Verified in a detached worktree at `9f1bd5b`** (so the exact tree was tested,
not my branch):

- `tests/test_workspace_improved.py`: **39 passed, 3 failed** — the same three
  pre-existing failures (`test_a_project_session_transcript_is_rendered`,
  `test_an_approval_card_sends_its_option_and_fields`,
  `test_a_mode_change_card_is_the_live_workspace_one`). The commit's two new
  tests pass.
- Full suite with `FISH_AUDIO_TOKEN=dummy-for-tests`:
  **1,271 passed, 6 failed** — the five known failures plus
  `test_mini_orb_face_app.py::test_the_fan_face_is_the_committed_dock_icon`,
  which **passes in the main repo** and fails only in a bare worktree (it reads a
  Dock-icon asset that lives outside the tree). The commit does not touch that
  test. Without a dummy token, 12 files error at collection exactly as the
  commit's own note says.

Documentation defects (real, all in this commit's docs):

1. **Decision number collision.** The commit adds
   `docs/decisions/0162-desktop-turn-completion-reconciles-with-journal.md`,
   but **0162 is already used** by `docs/decisions/0162-career-ca0-prechecks.md`
   (branch `feat/career-ca0-prechecks`). Two different records, one number.
2. **Missing index line.** `docs/decisions/README.md` has no entry for the new
   record (`grep -c desktop-turn-completion docs/decisions/README.md` → 0);
   `docs/AGENTS.md` §4 requires linking it.
3. **CHANGELOG placement.** The new entry is appended at the end of the file
   (after entries dated 2026-12-03/05) instead of the top, where every other day
   sits. The same commit also rewrites a `<commit>` placeholder inside the older
   0155 entry (`git revert <commit>` → `git revert f85dfa1`); filling a
   placeholder is fine, but it is an edit inside another dated entry.
4. Its CHANGELOG verification line ("1,263 passed, 14 failed, same as baseline")
   reflects an environment with no `.env`; in this environment the same tree is
   1,271 passed / 6 failed. The counts are not wrong for that environment, but
   they will confuse a later reader without the token caveat that is only in the
   entry's last sentence.

Code nit (minor, not blocking):

5. `settleAssistantFromBridge` re-schedules its 900 ms poll whenever the turn has
   not settled, with no attempt cap. A snapshot that never matches (for example a
   turn whose prompt is empty) polls until the turn ends. A small bound (say 40
   attempts, or stop when the live turn is gone) would remove the tail risk.

## Consequence
Before the two history lines merge, one side must renumber:

- Renumber the workspace record to the next free number (it is 0165 after this
  record) and add its `docs/decisions/README.md` line.
- Move its CHANGELOG entry to the top of the file.
- Optional: cap the completion poll in `workspace-improved.py`.

Nothing in `9f1bd5b` needs to be reverted; the workspace UI is better with it.

## Open questions / UNKNOWN
- The three pre-existing workspace failures are unrelated to this commit and
  predate it (they fail on the career branch too).
- Whether the owner sees the intended effect in the UI is not verified here; this
  review checks code and tests, not the rendered window.