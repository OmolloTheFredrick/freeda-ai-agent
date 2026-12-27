# Repository cleanup — status and remaining work

> **2026-12-19 update (branch `feat/repo-structure`, not yet merged):** root structure
> pass one landed — prototypes/experiments/icon scripts moved out of root, harnesses
> in `tests/harness/`, `freeda_app/integrations/` package started (mpesa + jira),
> `freeda.config.json` untracked, `pyproject.toml` is the config home. Test counts:
> 9 failed / 1641 passed, the same 9 failures as pristine main (all pre-existing).
> See `docs/PYTHON_ROBUSTNESS_PLAN.md` execution log.

**Prepared:** 2026-12-07 · **Basis:** the 2026-12-07 cleanup pass (main `e6e1eaf`)
**Companion:** `docs/REPOCLEANUP.md` (superseded history), `docs/CHANGELOG.md`
**Authority:** this is a working task list, not a plan of record. Phase status still lives in
`docs/IMPLEMENTATION_PLAN.md`.

## Done in this pass (2026-12-07)

- **`main` brought current and pushed.** `main` fast-forwarded `1645d84` → `e6e1eaf`: the
  252-commit branch chain plus **seven absorbed offshoots** are now on the trunk —
  `system_diagnostics`, media radio (`FREEDA_RADIO`), the TV bridge-token/error fix, the
  voice-fingerprint plan, the project-atlas refresh, the "never work on main" rule, and the
  desktop/mobile turn-completion fixes. Pushed to `origin/main`.
- **Tests:** `pytest tests/` 5 failed / 1349 passed → **5 failed / 1383 passed** (the same five
  pre-existing failures); `eval_memory` **41/41**, `eval_recall` **11/11**.
- **Decision number conflict fixed:** the absorbed TV record `0067` → `0171`
  (`docs/decisions/0171-tv-bridge-token-and-player-errors.md`), because `main` already owns
  `0067` (code-session rotation).
- **Local branches pruned** 36 → 5: `main`, the two `backup/*`, and the two kept below.
- **Worktrees pruned** 15 → 4: eleven clean ones removed; two kept for uncommitted work (below).
- **`.gitignore`** now ignores `orb_widget_gemini.py` and `workspace_ide_methods.patch`.
- **Bridge** re-exec'd onto `main` in place at 13:56 (pid unchanged, `ps` shows the absolute
  script path, pidfile rewritten).

## Still to do

> **2026-12-19 update (branch `feat/repo-structure`):** the structural migration this
> file anticipated is done — the root holds zero loose Python modules; everything lives
> in the installable `freeda_app` package (see `docs/PYTHON_ROBUSTNESS_PLAN.md` execution
> log and `docs/PROJECT_REFERENCE.md` §14b). The items below are about branches,
> worktrees and scratch files, not module layout, and remain open.


1. **Remote-branch prune.** 96 remote heads; ~93 are deletable (86 ancestors of `main` + 7
   absorbed offshoots). Keep `origin/main`, `origin/backup/model-tiers-pre-rebase`,
   `origin/backup/pre-cli-split`. A ready draft (`93` `git push origin --delete …` lines) was
   written to the session temp dir; regenerate or review it with `--dry-run` before running.
2. **Worktree `…/freeda-ai-code-native-c5c`** (`feat/code-native-c5c`) has uncommitted work:
   `code_backend.py`, `freeda_core/session_model.py`, `tests/test_sessions.py`,
   `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md`, `docs/IMPLEMENTATION_PLAN.md`,
   `docs/decisions/README.md`, and an untracked
   `docs/decisions/0061-code-session-model-listing.md` (its number may clash with the existing
   `0061-code-session-link-guards`). Commit or discard, then delete the branch.
3. **Worktree `…/freeda-ai-workspace-error-ui`** (`feat/workspace-improved-visuals`) has
   uncommitted `workspace-improved.py` and `tests/test_workspace_improved.py`. Commit or
   discard, then delete the branch.
4. **Delete the two kept branches** once (2) and (3) are resolved.
5. **Decide the two ignored scratch files** — `orb_widget_gemini.py` (the orb prototype ported
   into `orb_widget.py`, decision 0086) and `workspace_ide_methods.patch` (its change is already
   in `workspace.py`). Keep or delete; they were never tracked.
6. **Owner action:** restart the Freeda Desktop workspace to load `main` (the bridge is already
   on `main`).

## Kept deliberately

- `backup/model-tiers-pre-rebase`, `backup/pre-cli-split` — pre-rebase backups.
- Foreign copilot worktree (detached) under `~/.copilot/repos/copilot-worktrees/freeda-ai/…`.
- Safety bundle `freeda-pre-cleanup-2026-12-07.bundle` (all pre-cleanup refs) in the session
  temp dir; every deleted ref is also in the reflog.
