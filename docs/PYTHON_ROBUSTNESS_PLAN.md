# Python Robustness & Best-Practices Plan

**Prepared:** 2026-12-19 · **Basis:** direct audit of the repository on `main` (`git ls-files`, CI config, `ruff.toml`, `pytest.ini`, file sizes) plus the two predecessor cleanup documents · **Companions:** `docs/REPOCLEANUP.md` (2026-10-19, superseded history), `docs/REPO_CLEANUP_TODO.md` (2026-12-07 task list), `docs/PROJECT_REFERENCE.md` (structural reference).

**Authority:** this is a proposal. Nothing here is approved or scheduled until the owner says so; execution order and any deletion need owner sign-off. Where it states a fact about the repo, the fact was observed on 2026-12-19; re-verify before acting.

## 1. Where the repo stands today (audited 2026-12-19)

What is already in place — the baseline is better than the 2026-10-19 `REPOCLEANUP.md` describes:

- A real test suite: `tests/` holds 138 test files; `pytest.ini` sets `testpaths = tests`.
- CI (`.github/workflows/ci.yml`) with three jobs: ruff + `compileall` on Ubuntu, typecheck/lint of both Expo apps, and repo guards (no tracked secrets, no committed Expo native projects).
- A fully pinned `requirements.txt` (hundreds of packages, hash-less but version-pinned) and `requirements-dev.txt` with pytest only.
- `ruff.toml` configured for py312, line-length 120 — but restricted to `E9, F63, F7, F82`.
- `.gitignore` covering secrets, config, state, backups — with an explicit note on `probe_models.json`.

What is still missing or weak, measured against mainstream Python best practice:

| # | Gap | Evidence (2026-12-19) |
| --- | --- | --- |
| G1 | **No packaging metadata at root.** No `pyproject.toml`, no `setup.py`; the app is not a package. Tool config is scattered across `ruff.toml` and `pytest.ini`. | `ls` shows neither file; `freeda-cli/pyproject.toml` exists only for the CLI. |
| G2 | **Flat layout: 161 tracked Python files at repo root** (~85k lines), mixing product code, widgets, prototypes, patch scripts and experiments. | `git ls-files -- '*.py' \| grep -v /` = 161. |
| G3 | **Oversized modules.** `workspace.py` 10,471 lines, `workspace-improved.py` 4,291, `local_qwen_client.py` 3,546, `freeda.py` 2,970, `mobile_bridge.py` 2,774, `media_player.py` 2,641, `mini_orb.py` 2,427, `brains.py` 2,403. | `wc -l` on tracked root files. |
| G4 | **`workspace-improved.py` is a 4,291-line near-duplicate of `workspace.py`** sitting at root alongside `workspace_improvements.html`; its branch (`feat/workspace-improved-visuals`) is still an open cleanup item. | REPO_CLEANUP_TODO item 3. |
| G5 | **Nine `test_*.py` files at root are never run** — `pytest.ini` restricts `testpaths = tests`, so `test_jira.py`, `test_brain_rotation.py`, `test_codex_accounts.py`, `test_inplace_restart.py`, `test_media_history.py`, `test_memory_features.py`, `test_opencode_permissions.py`, `test_restart_cli.py`, `test_telegram_bridge.py` are dead weight or silently skipped coverage. | filenames at root vs `pytest.ini`. |
| G6 | **Lint selection is minimal** (`E9, F63, F7, F82` — syntax/undefined-name class only). No import sorting, no unused-import/variable detection (`F401`, `F841`), no bugbear-style rules, no formatting enforcement. | `ruff.toml`. |
| G7 | **No type checking** anywhere — no mypy/pyright config, no CI job, no typing gates even for `freeda_core`. | no config files; CI has no Python typing job. |
| G8 | **CI never runs the test suite.** The comment in `pytest.ini`/`ci.yml` says requirements cannot install on Linux because of mlx/pyobjc pins. Correct — but GitHub `macos` runners exist, and no attempt at a split-dependency test job has been made. | `ci.yml` has no pytest job. |
| G9 | **One monolithic `requirements.txt`** mixing core, desktop, media, MLX/torch, TTS, dev-adjacent and TV-control packages; no extras split, so a minimal install (server, CI, tests) is impossible. torch + mlx + spacy alone are multiple GB. | `requirements.txt`. |
| G10 | **No pre-commit hooks** — lint/format/secrets checks run only in CI, after push. | no `.pre-commit-config.yaml`. |
| G11 | **No dependency hygiene automation** — no pip-audit, no dependabot/renovate; a 300+ line pin file with unusual transitive entries (`httpx2`, `griffelib`, `chatool`, `uncalled-for`, `id`) that deserve an audit of what actually requires them. | `requirements.txt`; no config for either tool. |
| G12 | **No coverage measurement** — tests run blind; no `coverage` config or CI reporting. | no `.coveragerc`/coverage in dev reqs. |
| G13 | **No `.python-version`** or documented single version source; README says 3.12, CI uses 3.12, but nothing enforces it locally. | repo root. |
| G14 | **Leftover cleanup items from 2026-12-07** still open: ~93 deletable remote branches, two worktrees with uncommitted work, two ignored scratch files to decide. | `docs/REPO_CLEANUP_TODO.md`. |
| G15 | **Prototypes/experiments at root**: `hello_iskg.py`, `g4vtest.py`, `apply_freeda_patch.py`, `apply_mini_orb_patch.py`, nine `make_*_icon.py` scripts, `polish_dock_icons.py`, standalone HTML dashboards. | `ls` at root. |
| G16 | **README is stale** (setup section predates the pinned requirements; describes `iskg`-only). | recorded in PROJECT_REFERENCE §15. |

## 2. Target shape (mainstream best practice, adapted to this project)

```
freeda-ai-agent/
├── pyproject.toml          # ONE config home: project metadata, ruff, pytest, coverage, mypy
├── requirements/           # split pins: core.txt, desktop.txt, media.txt, mlx.txt, dev.txt
│   (or extras in pyproject + one constraints.txt — decide in R1)
├── freeda_core/            # already a package — stays the kernel
├── freeda/                 # NEW package, root modules migrate here in phases
│   ├── surfaces/           # freeda.py, workspace, orbs, widgets, media players
│   ├── bridges/            # mobile_bridge, telegram_bridge, server
│   ├── tools/              # the *_tools.py / *_tool.py layer
│   └── integrations/       # jira, gmail, mpesa, m365, career adapters
├── tests/                  # ALL tests, mirroring the package layout
├── scripts/                # evals, smoke checks, dev utilities
├── prototypes/             # clearly non-production experiments, own README
└── docs/, freeda-cli/, freeda-mobile/, freeda-tv/   (unchanged)
```

Key adaptations: the migration is **incremental and compatibility-first** — every move keeps a re-export shim at the old path until all importers (including `freeda-cli` subprocess invocations and documented owner commands like `python freeda.py`) are migrated. Entry-point scripts (`freeda.py`, `mobile_bridge.py`, `workspace.py`…) keep working at root as thin launchers until the owner agrees otherwise, because the owner's muscle memory and the CLI's wake commands depend on them.

## 3. Execution phases (each behind owner approval; smallest first)

### R0 — Repo hygiene finish (the 2026-12-07 leftovers)
- Resolve the two uncommitted worktrees (commit or discard), delete their branches.
- Prune the ~93 merged remote branches (draft already exists; review with `--dry-run` first).
- Decide `orb_widget_gemini.py` / `workspace_ide_methods.patch` / `workspace-improved.py`.
- **Gate:** owner approval for each deletion; nothing in R0 touches product code.

### R1 — Packaging foundation (no file moves)
- Add root `pyproject.toml`: project metadata, `requires-python = ">=3.12"`, and **migrate `ruff.toml` + `pytest.ini` + coverage config into it**. One config home.
- Add `.python-version` (3.12).
- Split `requirements.txt` into layered pins: `requirements/core.txt` (everything `freeda_core` + tools need), `desktop.txt` (pywebview/pyobjc), `media.txt` (yt-dlp/av/opencv), `mlx.txt` (mlx/torch/transformers/spacy/TTS), `dev.txt` (pytest, coverage, ruff, mypy, pip-audit). Root `requirements.txt` becomes the full union for the owner's machine, generated or documented.
- **Verify:** fresh venv from `core.txt` + `dev.txt` can run `pytest tests/ -q` — measure which imports fail; iterate until the suite passes. This is the evidence that the split is correct.

### R2 — Quality gates
- Widen ruff in steps, one rule family per commit, fixing or ignoring-with-reason: first `F` rest (unused imports/variables — expect many real findings), then `I` (import sorting), then `UP` (pyupgrade), then `B`/`SIM` selective. Keep `line-length 120`.
- Adopt `ruff format` (or document why not); run once as a single formatting commit, nothing else in it.
- Add `.pre-commit-config.yaml`: ruff lint+format, compileall, the two CI repo guards as local hooks. Optional per developer — CI remains the enforcer.
- Add mypy in **strictly gradual** mode: empty-ignore config, strict only for `freeda_core/` initially (the kernel is stdlib-only and small enough), everything else opted out per-module; tighten list over time. CI job alongside ruff.
- Add coverage measurement to the test command and a floor ratchet (start at measured %, never decrease).

### R3 — CI that actually tests
- Add a `macos-14` GitHub runner job: install `core.txt` + `dev.txt` only, run pytest. If core tests genuinely need mlx/pyobjc, mark them and split the suite (`pytest -m "not mlx"`); most of `freeda_core` is stdlib-only by design, so a large fraction should run even on Linux — verify and use the cheaper runner where possible.
- Add pip-audit (or `pip-audit --strict` in a non-blocking job first) and a dependabot config for pip + github-actions ecosystems.
- Keep the existing static job; add the secret-scan guard to pre-commit too.

### R4 — Root consolidation (the big one, done in slices)
Ordered by risk, each its own branch + owner approval:
1. **Dead weight first:** resolve the nine root `test_*.py` files — move the real ones into `tests/` (checking duplication: some may be obsolete copies), delete manual connectivity scripts or rename them `check_*.py` outside test discovery. Move `hello_iskg.py`, `g4vtest.py`, icon-generation scripts, patch utilities into `scripts/` or `prototypes/` with a README marking them non-production.
2. **Prototypes:** decide `ide.py`, `github.py`, `jira.py` (the mockup, not the client), `notes.py`, standalone HTML dashboards → `prototypes/` or delete (owner decision, per REPOCLEANUP priority 1).
3. **Package migration:** create `freeda/` and move modules in dependency order — integrations first (mpesa, jira, mail, media have no inbound deps from the core), then tools, then bridges/surfaces last. Each move: compat shim at old path, full test run, grep for subprocess/CLI references (`freeda-cli` invokes several scripts by path!), doc updates in the same commit.
4. **Split the giants** (only after moves settle): `workspace.py` 10.5k lines is the worst offender — extract Home view, widgets, approval-card rendering, bridge API into modules; `mobile_bridge.py` split ingestion/telegram/turn-loop; `local_qwen_client.py` per REPOCLEANUP priority 4. Preserve facades.
5. **Resolve the workspace duplication**: `workspace-improved.py` either replaces `workspace.py` properly or is deleted — the 4.3k-line parallel implementation cannot stay.

### R5 — Documentation alignment
- Rewrite README setup to match reality (pinned requirements, `.venv`, pyproject).
- Precedence table for config: `freeda.config.json` → `~/.freeda/config.json` → env → secrets file (one table, per REPOCLEANUP priority 3 item 5).
- Update PROJECT_REFERENCE and the root AGENTS.md tables as structure changes land.

## 4. Rules for every phase

1. One coherent cleanup per commit; behavior-preserving moves verified by the full suite + evals.
2. Never delete without: import grep (static + dynamic), subprocess/path grep in `freeda-cli` and docs, owner approval.
3. Compat shims stay at least one full release cycle after their move.
4. Test counts recorded before/after against your own baseline, per the root AGENTS.md report format.
5. The flag-off invariants, principal isolation and approval gates in the root AGENTS.md apply unchanged — a cleanup must never weaken a gate to make a test pass.
6. Owner restarts everything; report which processes need it after each merged phase.

## 5. Success measures

- Root tracked `.py` files: 161 → under ~40 (launchers + not-yet-migrated).
- `pytest` runs in CI on every PR with coverage reported.
- `pip install -r requirements/core.txt -r requirements/dev.txt` in a fresh venv runs the suite green.
- Ruff full `F`+`I`+`E`+`W` clean; mypy strict on `freeda_core`.
- Largest root file under ~1,500 lines; `workspace.py` split into focused modules.
- No test file outside `tests/`; no prototype mistaken for product.
