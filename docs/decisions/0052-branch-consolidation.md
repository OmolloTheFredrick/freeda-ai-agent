# 0052: Consolidate the open feature branches

- Date: 2026-11-25
- Status: accepted
- Source: review of the seven unmerged local branches against `main`

## Question

Seven local branches were unmerged. Which are worth landing on `main`, and which
would only add conflicts or regress the tree?

## Finding

Merged (each verified after its merge):

- `fix/mobile-background-audio-mode` — the bug was live on `main`:
  `index.tsx` called `setAudioModeAsync` without `shouldPlayInBackground`, so
  expo-audio paused playback when the app backgrounded. The branch routes every
  session change through `configureAudioMode()`. Clean merge (`3a4b3f2`).
- `fix/mobile-lint-errors` — cleared the `react-hooks` compiler findings that
  kept `npx expo lint` red. It conflicted in `index.tsx` and `MediaPlayer.tsx`
  (189 commits behind); rebased, keeping `main`'s newer narration code,
  restoring the still-used `HistoryTurn` import, deriving the no-token status at
  render, and folding in the one finding `main` had grown since. `tsc` and lint
  are clean (`0d7e6a7`).
- `ci/basic-pipeline` — adds `.github/workflows/ci.yml` (ruff + `compileall`
  for Python, `tsc` + `expo lint` for `freeda-tv` and `freeda-mobile`, and
  secret/generated-native guards) and `ruff.toml`. Merged once the mobile lint
  branch landed (`04f83b0`); `ruff check .` then flagged a genuine `F821` in
  `opencode_permissions.py`, fixed by a `TYPE_CHECKING` import (`b1b09b7`).

Left unmerged:

- `docs/project-atlas-refresh` — the snapshot is 183 commits stale; refreshing
  it now would document an older tree.
- `fix/codex-code-mode-timeout-guard` — already present in `main` (`2666-2680`).
- `backup/model-tiers-pre-rebase`, `backup/pre-cli-split` — superseded and
  conflicting; they are backups, not work to land.

## Consequence

`main` carries the audio fix, a clean mobile lint, and a CI pipeline. The four
remaining branches are left alone. The pipeline's steps were reproduced locally:
ruff clean, `compileall` exit 0, both apps `tsc`/`expo lint` exit 0, no tracked
secrets or generated native dirs, and the Python suite at 731 passed.
