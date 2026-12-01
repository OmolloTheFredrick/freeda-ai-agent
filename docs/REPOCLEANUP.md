# Repository Cleanup Plan

> **Superseded (2026-12-02).** This proposal describes the repository as of 2026-10-19; several of its
> findings (for example, "there is no automated test suite") are now out of date. Cleanup work is tracked
> in `IMPLEMENTATION_PLAN.md` and the plans in this folder. Kept for history.

**Prepared:** 2026-10-19
**Scope:** `techcrunch-widget` repository
**Purpose:** Give a future agent a prioritized, evidence-based cleanup plan. This file is a proposal; no app files are marked for deletion automatically.

## Current shape

The maintained desktop experience is the composite app in `freeda.py`, with its assistant/orb modules and backend services. `freeda-cli/` is a separate CLI package for backend lifecycle and launching the desktop app. The project also contains standalone widget generations, self-contained UI mockups, patch scripts, and experiments.

At preparation time, the root has 29 Python files and about 16,990 lines. The largest active-looking files are `freeda.py` (2,346 lines), `youtube.py` (2,070), `local_qwen_client.py` (995), `mini_orb.py` (884), and `orb_widget.py` (644). The CLI has recently been split into smaller modules. `requirements.txt` pins only `iskg==0.4.12`; there is no automated test suite or complete root dependency manifest.

The root README identifies `freeda.py` as the desktop app. `main.py` and `news_widget.py` remain separate news applications, so they should not be confused with the composite app.

## Cleanup principles

1. Confirm intended product behavior before removing a standalone app or prototype.
2. Search imports, dynamic imports, subprocess calls, documented commands, and user config references before moving or deleting files.
3. Make one coherent cleanup per commit. Keep refactors behavior-preserving and record removed paths in the commit description.
4. Add a lightweight smoke check before broad deletion or module moves. There is currently no automated test suite.
5. Keep machine-specific config, credentials, logs, caches, and generated packaging files out of Git. Use example config files for shareable defaults.

## Priority 1: Decide what is still a product

### Standalone apps that overlap the composite dashboard

| Files | Why they are candidates | Suggested action |
|---|---|---|
| `main.py`, `news_widget.py` | Both provide standalone RSS/news experiences and use the local Qwen client. The composite dashboard also embeds a news panel. | Decide whether one standalone news app should remain supported. If neither is needed, archive or remove them and their exclusive helpers (`rss.py`, `cache.py`) only after checking imports and saved-data needs. |
| `weather_widget.py` | Standalone weather app; `freeda.py` has its own clock/weather panel and polling loop. | Remove only if users no longer launch it separately; otherwise label it as a supported standalone app or extract shared weather service code. |
| `system_widget.py`, `metrics_widget.py` | Two separate standalone system-monitor implementations; the composite app also renders system metrics. | Choose one standalone implementation or retire both. Compare metric coverage and user workflows before consolidating. |
| `jira_widget.py` | Standalone Jira board UI alongside Jira UI embedded in `freeda.py`. | Decide whether it is a supported alternate view. Preserve `jira_client.py` and `jira_tools.py`, which serve the composite app and assistant tools. |
| `recent_work_widget.py` | Standalone recent-file UI overlaps `recent_work.py`, which is wired into the composite app. | Retire or label the standalone version after confirming nobody uses its separate layout or scan behavior. |

### UI prototypes with no connected services

`github.py`, `ide.py`, `jira.py`, and `notes.py` contain long front-end demonstrations. Their inspected modules have no service client or real backend bridge; `jira.py` is distinct from the working `jira_client.py`/`jira_tools.py` integration.

Ask whether these are still design prototypes. If not, remove them in one commit and update the README, atlas, and any launcher references. If their mockups have design value, move them under a clearly named `prototypes/` directory and mark them as non-production in their own README.

## Priority 2: Remove confirmed development leftovers safely

| Candidate | Evidence | Safe cleanup path |
|---|---|---|
| `g4vtest.py`, `hello_iskg.py` | Tiny experiments; not referenced by the composite app or CLI. | Check shell scripts and personal launch instructions for references, then delete or move to `examples/` if they still teach something useful. |
| `apply_freeda_patch.py`, `apply_mini_orb_patch.py` | Large source-rewriting utilities that replace exact text and create `.bak` snapshots. Git history is now available. | Search for real invocation in scripts/docs. If unused, delete them; use ordinary commits for future edits. If retained, add dry-run mode, explicit target validation, and tests before continued use. |
| `freeda.py.bak`, `freeda.py.bak2` (if present locally) | Ignored local snapshots, not tracked source files. | Do not add them to Git. Check that the current source is committed and the backups contain no unique recovery work, then remove locally. |
| `ytsearch.py` | Standalone search command; the main media module also contains search behavior. | Search for imports and user workflows. Keep it if it is a useful CLI; otherwise merge its unique helper into the media service or remove it. |
| `test_jira.py` | Manual connectivity script rather than an automated test suite. | Rename to `check_jira_connection.py` or replace it with focused automated client tests so its role is obvious. |

Do not remove `orb_widget.py`, `assistant.py`, `local_qwen_client.py`, `jira_client.py`, `jira_tools.py`, `recent_work.py`, or `youtube.py` as “duplicates”: these are used by the composite app or assistant flows.

## Priority 3: Make dependencies and configuration reproducible

1. Inventory imports in the desktop app, CLI, optional media path, PyClaw integration, and MLX server. Record which are required versus optional.
2. Replace the incomplete root `requirements.txt` with a complete, maintainable dependency declaration. Consider separate extras for desktop, media, agent/PyClaw, and Apple Silicon MLX rather than forcing MLX onto other platforms.
3. Keep `freeda-cli/pyproject.toml` as the CLI package definition, but document whether the CLI can be installed by itself or is expected to share the desktop app's `.venv` (currently `freeda wake` needs the app dependencies in that same environment).
4. Keep `freeda.config.json` local and ignored. Maintain `freeda.config.example.json` as a valid portable template with placeholder model paths; never commit absolute user paths or API credentials.
5. Review configuration precedence across CLI config, `FREEDA_*` variables, `.env`, and PyClaw's `~/.pyclaw/pyclaw.json`. Document one precedence table and share parsing where doing so will not introduce an import cycle.

Acceptance: a fresh environment can be created from documented commands, `freeda --help` works, `freeda config` shows the selected source, and the desktop app reports a clear error for any missing optional dependency.

## Priority 4: Break up large active modules

Refactor only after adding smoke checks for existing behavior. Preserve public module APIs or add compatibility imports during migration.

- **`freeda.py` (2,346 lines):** move embedded feature logic into domain modules such as `news_service.py`, `weather_service.py`, `system_metrics.py`, and `jira_dashboard.py`. Keep `freeda.py` as a window/layout composition root. Avoid moving all HTML into Python modules; standalone HTML/CSS/JS assets can make UI changes easier to review.
- **`youtube.py` (2,070 lines):** separate media search/resolution, player/window lifecycle, persistent queue/preferences, and mini-dock behavior. Keep a small facade for existing functions called from `freeda.py` and assistant tools.
- **`local_qwen_client.py` (995 lines):** separate OpenAI-compatible HTTP streaming, provider configuration, and PyClaw run/session orchestration. Keep `LocalLMClient` as a stable facade because it is used by the app and standalone news programs.
- **`mini_orb.py` (884 lines) and `orb_widget.py` (644 lines):** consider separating window/state coordination from page markup and browser-side interaction code. Preserve the Python bridge names used by `assistant.py` and `freeda.py`.

For each extraction, move one responsibility, run Python compilation plus an app/CLI smoke check, and compare the user-visible path before proceeding to the next module.

## Priority 5: Reduce duplicated UI and configuration logic

- Compare the embedded and standalone implementations before deciding whether to delete or share code. A shared service module is usually safer than importing a standalone window module into `freeda.py`.
- Consolidate duplicate RSS parsing/cache behavior only if both standalone news apps remain supported.
- Centralize endpoint/model resolution so `freeda-cli` and `LocalLMClient` agree on config file order, environment overrides, host formatting, and model path expansion.
- Move long embedded CSS/JS strings into static assets in small steps. Keep the Python bridge contract explicit and add an offline/local asset strategy before removing CDN dependencies from prototypes.
- Audit repeated constants, environment parsing, and URL construction after the module splits; avoid creating a generic framework for one-use helpers.

## Suggested execution order

1. Confirm which standalone apps/prototypes are intentionally supported.
2. Add smoke tests for the primary assistant, local endpoint/config resolution, CLI parser, and CLI status behavior; keep Jira connectivity as a separate integration check.
3. Complete dependency declarations and validate a fresh environment.
4. Remove clearly unused experiments and obsolete patch utilities; update docs in the same commit.
5. Refactor `freeda.py`, `youtube.py`, and `local_qwen_client.py` one responsibility at a time.
6. Revisit duplicated standalone widgets and prototypes, deleting only those the owner has identified as retired.

## Expected verification for cleanup work

- `python -m compileall` (or equivalent) succeeds for the app and CLI modules.
- `freeda --help`, `freeda config`, and `freeda detect` work in the documented environment.
- `freeda status` reports configured endpoint/model health when available and a useful not-running state otherwise.
- `freeda wake` launches `freeda.py` with the same interpreter/environment as the CLI; `freeda power down` leaves unrelated listeners alone.
- `python freeda.py` reaches its main window setup without import errors when dependencies and configuration are present.
- `rg` confirms no imports, docs, scripts, or launch instructions still point to any removed or moved file.
- README, `docs/PROJECT_ATLAS.md`, and this plan are updated when the supported entry points or file ownership changes.
