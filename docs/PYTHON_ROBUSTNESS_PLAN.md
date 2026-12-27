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
| G17 | **`freeda.config.json` is tracked in git and contains the owner's absolute machine paths** (`/Users/fredomollo/.lmstudio/...`). It is listed in `.gitignore`, but ignore rules do not apply to tracked files — so the repo's own rule (REPOCLEANUP priority 3 item 4: keep it local, commit only the example) is currently violated. | `git ls-files` includes it; content inspected 2026-12-19. No secrets in it, but machine-local paths leak and every clone fights the owner's local edits. |
| G18 | **No logging framework anywhere.** 85 root files use `print()`; exactly 1 tracked file imports `logging`; `freeda_core` uses it nowhere — despite `loguru` already being pinned in `requirements.txt`. Diagnostics vanish into stdout of detached GUI processes. | grep counts, 2026-12-19. |
| G19 | **260 distinct `FREEDA_*` environment variables** control behaviour with no central registry — discovering a flag means grepping. | `grep -rhoE "FREEDA_[A-Z_0-9]+"` sorted unique, 2026-12-19. |
| G20 | **Import-time side effects.** Modules resolve `~/.freeda` paths at import time (`code_backend.SETTINGS`, `usage_metrics.LEDGER`, `freeda_sessions.INDEX_PATH`, ...), which already caused a real incident (tests rewrote live state; decision 0040, documented in `tests/conftest.py`). ~40 root files reference `Path.home()`. | `tests/conftest.py` docstring; grep, 2026-12-19. |
| G21 | **`sys.path` manipulation in runtime modules** (`terminal.py`, `media_control_tool.py`, `brains.py`) — a symptom of the app not being an installed package. | grep `sys.path.insert`, 2026-12-19. |
| G22 | **Loose HTML assets at root** mix production (`workspace_home.html`) with demos (`ihsan-demo-dashboard.html`, `inbox_dashboard.html`, `workspace_improvements.html`); no `assets/` or template separation. | `git ls-files '*.html'`, 2026-12-19. |
| G23 | **Odd tracked entries at root**: `pyclaw-use` (an extensionless executable Python script), `music-player-isolated/` (a standalone player prototype), `freeda-avatar.jpg`. | `git ls-files`, 2026-12-19. |
| G24 | **31 silent `except Exception: pass` in `freeda_core`** — many are deliberate best-effort design (retrieval must never delay a turn), but none are individually justified; an audit should mark intentional ones with a comment or narrow the catch. | grep count, 2026-12-19. |
| G25 | **`requirements.txt` is not cleanly installable**: uv's resolver reports it unsatisfiable (`fsspec==2026.9.0` pinned while a dependency caps `fsspec<=2026.6.0`), and it pins **editable Git URLs of this very repository** (`-e git+...freeda-ai-agent.git#egg=freeda_cli` and `-e git+...pyclaw.git`) — a fresh install should use `-e ./freeda-cli` locally and a pinned pyclaw, never the repo's own GitHub remote. Discovered while building the venv on 2026-12-19; pip (lenient resolver) installs it with warnings, uv (strict) refuses. |

## 2. Target shape (mainstream best practice, adapted to this project)

```
freeda-ai-agent/
├── pyproject.toml          # ONE config home: project metadata, ruff, pytest, coverage, mypy
├── requirements/           # split pins: core.txt, desktop.txt, media.txt, mlx.txt, dev.txt
│   (or extras in pyproject + one constraints.txt — decide in R1)
├── freeda_core/            # already a package — stays the kernel
├── freeda_app/             # NEW package, root modules migrate here in phases
│                           # (NOT `freeda/`: that collides with the `freeda.py`
│                           # launcher module — decision 0204)
│   ├── surfaces/           # freeda.py, workspace, orbs, widgets, media players
│   ├── bridges/            # mobile_bridge, telegram_bridge, server
│   ├── tools/              # the *_tools.py / *_tool.py layer
│   └── integrations/       # jira, gmail, mpesa, m365, career adapters
├── assets/                 # production HTML/CSS/JS the surfaces embed, one owner per file
├── tests/                  # ALL tests, mirroring the package layout
├── scripts/                # evals, smoke checks, dev utilities, icon generators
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
- **Untrack `freeda.config.json` (G17):** `git rm --cached freeda.config.json`, confirm `freeda.config.example.json` is a valid template, note it in the changelog. The owner's local file stays on disk untouched. Owner approval first — this changes what a fresh clone sees.
- **Logging decision (G18):** adopt `loguru` (already pinned) or stdlib `logging` — one decision record — starting with the long-running processes (`mobile_bridge`, `workspace`, `freeda.py`) where print output is already captured to `~/.freeda/logs/`. Not a rewrite sweep: new code uses the logger, old prints migrate opportunistically.

### R2 — Quality gates
- Widen ruff in steps, one rule family per commit, fixing or ignoring-with-reason: first `F` rest (unused imports/variables — expect many real findings), then `I` (import sorting), then `UP` (pyupgrade), then `B`/`SIM` selective. Keep `line-length 120`.
- Adopt `ruff format` (or document why not); run once as a single formatting commit, nothing else in it.
- Add `.pre-commit-config.yaml`: ruff lint+format, compileall, the two CI repo guards as local hooks. Optional per developer — CI remains the enforcer.
- Add mypy in **strictly gradual** mode: empty-ignore config, strict only for `freeda_core/` initially (the kernel is stdlib-only and small enough), everything else opted out per-module; tighten list over time. CI job alongside ruff.
- Add coverage measurement to the test command and a floor ratchet (start at measured %, never decrease).
- **Flag registry (G19):** one generated table (module or doc) of all 260 `FREEDA_*` vars with default, consumer module and plan reference — generated from the code by a script in `scripts/`, verified in CI so a new flag without a registry entry fails the build. No behaviour change.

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
6. **Kill `sys.path` hacks (G21)** as modules land in the package — they exist only because nothing is installed; an editable install (`pip install -e .`) removes the need.
7. **Lazy path resolution (G20):** migrate import-time `Path.home()` resolution to accessor functions in `freeda_core/paths.py` (which already exists for this purpose). Slice by module; `tests/conftest.py` can then drop its pre-import env workaround for the migrated modules. This is the fix for the decision-0040 class of bug, not just tidying.
8. **Assets and odd entries (G22, G23):** production HTML into `assets/` with the surface that embeds it; demo dashboards to `prototypes/`; decide `pyclaw-use` (move into `freeda-cli` proper as a subcommand or script entry point) and `music-player-isolated/`.
9. **Silent-catch audit (G24):** one pass over the 31 `except Exception: pass` sites in `freeda_core`; intentional ones get a one-line justification comment, unintentional ones get logging or narrowing. No behaviour change in this pass.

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
- `freeda.config.json` untracked; no machine-absolute paths in any tracked file (`git grep` guard in CI).
- Zero `sys.path.insert` in runtime modules; zero import-time `~/.freeda` resolution outside `freeda_core/paths.py`.
- Every `FREEDA_*` flag listed in the generated registry; long-running processes log through the chosen framework.

---

## Execution log (status notes — detail in IMPLEMENTATION_PLAN.md when merged)

- **2026-12-19, branch `feat/repo-structure`:** R1 partially landed (pyproject
  config home, `.python-version`, `freeda.config.json` untracked). R4 slices 1–4
  landed: prototypes/scripts/assets reorganised; the eight root harnesses moved
  to `tests/harness/` and are now all driven by `tests/test_harnesses.py`
  (previously three of nine); `test_jira.py` became `scripts/check_jira_connection.py`;
  `freeda_app/integrations/` created with the mpesa (7 modules) and jira (2 modules)
  families migrated without shims. Requirements split (rest of R1) not yet done.
  Remaining root `.py` count and test counts: see the final commit's report.
- **2026-12-19 (later), branch `feat/repo-structure`, through commit `d1912b8`+:** the R4
  migration completed. Every remaining root module moved into `freeda_app/`
  (`bridges/`, `workers/`, `surfaces/`, `cli/` joined the earlier subpackages);
  **the checkout root now holds zero loose Python modules**. The package is
  pip-installable (build-system + package list in `pyproject.toml`; editable
  install verified; `freeda-server` and `freeda-orb` console scripts for the two
  entries exposing `main()`). Migration-required fixes, all in the migration
  commits: intra-package imports are absolute throughout (surfaces and cli entries
  still execute as scripts or load by path, where relative imports cannot
  resolve); freeda-cli resolves scripts through the package (`package_file()` in
  `freeda_cli_utils.py`); `brains._repo_dir` scans for the package layout; the
  apps registry spawns from `freeda_app/surfaces/`; `macos_app` icon lookup falls
  back to the repo root; `workspace_improvements.html` joined `assets/`.
  Verification (2026-12-19): pytest **6 failed / 1644 passed** — the identical
  pre-existing baseline failures on main (3 incomplete workspace-improved, codex
  adapter, mini-orb dock icon, turn-recovery continue; the 3 midnight-flaky
  calendar tests pass outside midnight); harnesses 7/7 applicable pass (the
  telegram harness fails on pristine main too); eval_memory 41/41, eval_recall
  11/11; ruff clean. Still open from R1: the requirements split (G25). Still open
  from R4: console-script `main()` wrappers for the remaining entries, the
  `workspace.py`/`workspace-improved.py` giants (slices 5+), lazy path resolution
  (G20), the sys.path audit (G21), logging decision (G18), env registry (G19).

- **2026-12-20, same branch:** the loose non-Python entries followed the layout
  (G22/G23 slice). `freeda-avatar.jpg` moved to `assets/`; `pyclaw-use` moved to
  `scripts/` (it is invoked by bare name through PATH, so the repo-internal move
  changes no resolution; the freeda-cli subcommand idea stays open). The image
  lookups fixed properly rather than patched per module: `asset_path()` in
  `freeda_app/paths.py` is the single resolver (assets/ first, repo root as the
  legacy fallback for icons generated before the move), used by all three
  surface embedders — this also repaired the avatar, which the module migration
  had silently broken (the lookups resolved beside the module). Icon generators
  in `scripts/icons/` now write into `assets/`; `macos_app` probes assets/.
  Verification: pytest unchanged at 6 failed / 1644 passed (the pre-existing
  baseline set).

- **2026-12-20 (giant-splitting, phase 1 — asset extraction):** the surfaces carried
  their frontends as inline string literals; all large blocks extracted verbatim
  into `assets/` (byte-identical, ast-based), modules read them back at import.
  `workspace.py` 10,474 -> 6,172; `workspace-improved.py` 4,293 -> 1,385;
  `freeda.py` 2,970 -> 2,009; `media_player.py` 2,641 -> 2,024; `mini_orb.py`
  2,427 -> 947; **six files graduated under the 700-line rule** (`orb_widget`,
  `music_player`, `ide`, `jira_widget`, `system_widget`, `terminal`). The freeda-tv
  orb builder now reads `assets/orb_widget.html` directly instead of regexing the
  python module. Phase 2 — the pure-Python giants (`workspace.py` 6,172,
  `local_qwen_client` 3,548, `mobile_bridge` 2,774, `brains` 2,406) — is
  function-level surgery, one file per session: extract leaf helpers into
  sibling modules, keep the original module as the API facade so imports and
  by-path loading keep working.
- **2026-12-20 (giant-splitting, phase 2 — first function-level split):** `gitkit.py`
  (1,007 lines) split by its section banners into `gitkit_core` (Repo/validation),
  `gitkit_github` (gh CLI client), `gitkit_ai` (AI actions), `gitkit_pages` (UI
  fragments), with the original module as a thin re-exporting facade; graduated
  under the 700-line rule. Process lesson recorded in the commit: carry the
  module header constants explicitly when cutting by section banners — one
  regression (dropped `MAX_OUT` etc.) was caught by tests and fixed the same
  session. Verification: pytest 6 failed / 1645 passed, baseline set only.

- **2026-12-20 (R1 completed — uv workspace):** the repository is now a full uv
  workspace. `freeda_core/` moved to `core/` and `freeda_app/` to `app/` (import
  names unchanged); the root `pyproject.toml` is the virtual workspace root
  (`package = false`, members `core`, `app`, `freeda-cli`, `[tool.uv.sources]`
  workspace wiring); each member carries its own `pyproject.toml` with real
  per-member dependencies — `freeda-core` is pure-Python and installable on
  Linux, which unblocks the R3 CI test job. Two dependency findings enforced by
  the resolver, recorded as decisions: the `pyclaw` import package is the
  `openclaw-py` PyPI distribution, not the `9v2/pyclaw` git pin the frozen
  requirements.txt carried (0205); the mlx stack cannot resolve as published
  (`mlx-openai-server` wants mlx < 0.32, `mlx-audio` wants >= 0.32.4) so it
  lives in the `mlx` extra behind a documented resolver override (0206).
  Pip compatibility is preserved as generated layers: `requirements/core.txt`
  and `requirements/app.txt` compiled with `uv pip compile` (flow documented in
  `requirements/README.md`); `pip install` of all three members verified.
  `uv sync --all-packages --all-extras` builds the whole environment, mlx
  included. Also in the conversion: `--import-mode=importlib` for pytest with
  the sibling-import fix in `tests/conftest.py`; ruff joined the dev
  dependency-group; `github-copilot-sdk` was found missing by a lazy-import
  audit and added; missing `pathlib` imports in two icon scripts fixed.
  Verification: see the conversion commit's report.
- **2026-12-20 (workspace consolidation):** everything the application uses now
  lives inside the workspace members. `assets/` moved into
  `app/freeda_app/assets/` as declared package data — the frontend the surfaces
  embed ships inside the distribution; resolution centralised on `assets_dir()`
  (24 read sites, 13 surfaces, the freeda-tv builder, the icon generators and
  the asset tests all follow). `pyclaw-use` is a real freeda-cli console script
  instead of a loose script on PATH. The frozen root pin files
  (`requirements.txt`, `constraints.txt`, `requirements-dev.txt`) are superseded
  by the workspace and moved into `requirements/` as `legacy-*` with a
  do-not-install notice. Stale `freeda_assistant.egg-info` and root
  `__pycache__` removed. What deliberately stays at root: tests/ (owner's call),
  `scripts/` (repo-level dev utilities), `prototypes/` (nothing production
  references it), `docs/`, `config/`, user state (`.env`, `freeda.config.json`),
  and the three non-Python apps (`freeda-mobile/`, `freeda-tv/`, `website/` —
  uv workspaces are Python-only). Verification: pytest 6 failed / 1645 passed
  (baseline set only), harnesses pass, eval_memory 41/41, ruff clean.
- **2026-12-20 (giant-splitting, phase 2 continued — 3 graduations):**
  `media_store` 717 -> 649 (video/movie families to `media_store_av`),
  `skill_tools` 784 -> 683 (skills.md format layer to `skill_format`),
  `assistant` 717 -> 537 (markdown/speech rendering to `assistant_formatting`).
  **29 files remain pinned.** The session refined the extraction checklist
  after the dropped-dependency regression bit three times (gitkit constants,
  skill_tools constants, assistant functools). The checklist for every future
  split: (1) cut on section banners or coherent pure-function blocks;
  (2) carry or explicitly re-home every module-header constant and import the
  moved block uses — check *usage*, not just the top of the file;
  (3) run an undefined-name scan over the new module (AST walk or pyflakes);
  (4) run the file's own tests before touching anything else;
  (5) keep the facade import at the *end* of the original module when the
  extracted module imports back from it. pytest 6 failed / 1645 passed
  throughout — baseline only.
- **2026-12-20 (giant-splitting, phase 2 continued — the circular-pair pattern
  replaces end-of-file imports):** eight more graduations: `mem` 932 -> 663
  (read family to `mem_read`, aimemory migration to `mem_migrate`),
  `freeda_cli_tv` 935 -> 646 (probe/parse pipeline to `freeda_cli_tv_probe`),
  `context` 987 -> 685 (config discovery/normalisation to `context_config`),
  `career_browser` 829 -> 657 (field-plan family to `career_fill`, pure and
  acyclic), `movie_providers` 912 -> 658 (vidy cipher + provider resolution to
  `movie_providers_upstream`), `archive` 1,049 -> 658 (read family to
  `archive_read`, the forgetting cascade to `archive_forget`), `song_info`
  1,061 -> 648 (tags/facets to `song_info_tags`, lyrics/research enrichment to
  `song_info_enrich`), `gmail_tool` 784 -> 629 (MIME parsing to `gmail_mime`,
  the tool spec as data to `gmail_spec`), `copilot_agent` 798 -> 685
  (sdk-translation helpers + `_Turn` to `copilot_translate`) and the last
  pinned test file `test_home_inbox` 743 -> 672 (flag + gmail-source tests to
  `test_home_inbox_sources`). **14 files remain pinned**, all production code.
  The session's architectural lesson, now the standard pattern: the ordered
  end-of-file facade import breaks whenever the *leaf* is imported first
  (partially-initialized-module ImportError), and any internal facade call to a
  moved name bypasses the suite's monkeypatching (`test_tv_state` and
  `test_modes_config` caught both). The codified replacement: (1) the facade
  re-exports leaf names **lazily via PEP 562** (`__getattr__` + a name->leaf
  map), so neither import order can circularly break; (2) leaves static-import
  what they need back from the facade — safe because the facade never imports
  leaves at module level; (3) internal facade calls to moved names resolve
  through `sys.modules[__name__]` so `monkeypatch.setattr(facade, ...)`
  keeps working — monkeypatching facade names is an established suite-wide
  test pattern; (4) constants swept into a leaf that tests patch must move
  back or be read through the facade at call time; (5) pure leaves with no
  back-dependency (career_fill, gmail_mime/gmail_spec) need none of this —
  plain top-level imports. Also: never run `ruff --fix` broadly — a
  speculative autofix stripped needed imports across nine files and was
  reverted wholesale; the project's lint selects only E9/F63/F7/F82 anyway.
  (6) extracting a decorated method must carry the decorator — a stranded
  `@staticmethod` silently corrupted the next method and dropped the class
  attribute tests bind directly (`CopilotCodeAgent._describe`; rebind with
  `_describe = staticmethod(_describe)` in the class body).
  pytest 6 failed / 1645 passed throughout — baseline set only; eval_memory
  41/41 after the archive split.

- **2026-12-20 (giant-splitting, phase 3 — the program completes):** the last six
  pins graduated in one push, and the ratchet file now reads **zero grandfathered
  pins, nothing over budget** across 484 files. `live_turn` 1,496 -> 688
  (journal/fold reading to `live_turn_journal`, inquiry/claim to
  `live_turn_inquiry`), `code_task_tools` 982 -> 619 (shared state classes to
  `code_task_state`, finalization/worktree to `code_task_finalize`), `mini_orb`
  947 -> 390 (window plumbing and the interaction state machine to
  `mini_orb_windows` — the write-through-facade pattern: every state mutation in
  the leaf assigns `_facade().NAME` so test monkeypatching sees it), `freeda.py`
  2,009 -> 665 (widget data, loops, layout maths, mini-apps and entry points to
  five `freeda_*` leaves), `local_qwen_client` 3,548 -> 688 (the 87-method
  client class split into thirteen `lqc_*` leaves with one-line delegates in the
  facade class), and `workspace.py` 6,172 -> 681 (homefeed/calendar rendering,
  page assembly and the project service out; `WorkspaceApi`'s 153 methods split
  into six `wsapi_*` leaves by contiguous method region). New lessons, codified:
  (7) by-path loading breaks `sys.modules[__name__]` — surfaces load without
  registering, so `_facade()` falls back to a globals-backed shim;
  (8) canonical mutable state lives in the facade when tests patch it there —
  leaf reads *and writes* go through the facade or the bindings diverge
  silently (the suite deadlocked on the owner's real file lock before this was
  understood); (9) same-leaf internal calls to patched names must also route
  through the facade (`test_brain_order`); (10) blanket regex rewriting
  corrupts local variables that share a patched name — scan for shadowing
  first; (11) giant-class extraction: methods become plain functions taking
  `self` first, the facade class keeps compacted one-line delegates, and each
  leaf family needs its own resolver helper — one shared `_leaf()` name
  misroutes everything; (12) `_facade().CONST` in a def signature evaluates at
  import time — circular-import death; (13) `@classmethod`/`@staticmethod`/
  `@property` must survive as delegates with the same decorator;
  (14) the regex rewrite pass hits user-facing strings, docstring prose and
  f-string prompt text — an AST/tokenize scan-and-repair pass over string
  literals is part of every extraction now; (15) a nested extraction must not
  append a second `_facade()` shadowing the first — one such shadow broke every
  home page render (46 suite failures) and was caught only by the full suite.
  Verification: pytest 6 failed / 1645 passed — the identical pre-existing
  baseline set; ruff clean; brain-rotation, media-history and inplace-restart
  harnesses green; `check_file_length.py` reports 484 files, 0 pins. Commit
  `be1a586` on `feat/repo-structure`. **R4's file-length goal is met: every
  Python file in the repository is under 700 lines.**

- **2026-12-20 (merge validation on `feat/ihsan-persona-controlbook`):** merging
  `feat/repo-structure` into the Ihsan persona branch exposed one real migration
  regression plus stale pre-refactor test literals. The launcher face lookup still
  probed only beside `surfaces/freeda.py` even though the committed avatar is package
  data, and `FREEDA_IDENTITY` named a non-existent `.png`; `_launcher_face_uri` now
  uses `Identity.icon_path()` and the committed `freeda-avatar.jpg` fallback. The
  workspace-improved, turn-recovery and Codex failures were newer behaviour whose
  tests still pinned old exact strings/event order; the tests now pin the current
  semantics instead. `freeda-core` also declared neither the controlbook validator's
  `jsonschema` dependency nor the two Ihsan subpackages in its setuptools package
  list; both are fixed and verified in a wheel build. The six fixed tests are no
  longer deselected in CI, and the pytest job syncs all workspace packages after a
  dry run showed the root-only sync installed only six dev-tool packages. Decision
  0235 records the sweep. Verification: the four focused regression files **99 passed**; full suite
  **1,821 passed / 6 failed → 1,827 passed**; ruff clean on touched files;
  `check_file_length.py` clean (**532 files**, zero pins).
