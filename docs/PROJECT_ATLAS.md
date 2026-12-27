# Project Atlas: Freeda AI

> **Updated:** 2026-12-21
> **Branch / scan point:** `feat/ihsan-persona-controlbook` at `ff7dfe0`
> **Base:** `main` at `b66c3ff` (168 commits behind this branch at scan time; the branch is 12 commits ahead of its remote tracking branch)
> **Method:** direct working-tree inspection, `git` and package metadata (`pyproject.toml`, `uv.lock`, `.github/workflows/ci.yml`). Not a runtime or credential audit.
> **Confidence:** High for tracked source structure; provider credentials, local models and live UI behavior remain machine-dependent.
> **Purpose:** codebase and onboarding map. This is not a status document or change plan; status belongs in `docs/IMPLEMENTATION_PLAN.md`.

## 1. Executive summary

Freeda is a Python AI assistant with several macOS surfaces: an orb launcher, a mini launcher orb, a workspace window with a display-only Home view, and standalone media/terminal surfaces. It also includes an Expo phone app, a Telegram bridge, a TV app, a hosted-server variant and a `freeda` control-panel CLI.

The repository is now a **uv workspace** with three installable members:

```text
core/        freeda-core   kernel: memory, sessions, policy, coding agents, planner
app/         freeda-app    surfaces, bridges, runtime, tools, integrations, workers
freeda-cli/  freeda-cli    the `freeda` control-panel CLI
```

Tracked application Python lives inside those packages. The root is a virtual workspace aggregator (`pyproject.toml`, `package = false`); a few legacy/prototype files remain untracked in the working tree and are not part of the package layout.

At this branch point, the repository also contains the **Ihsan three-persona demo** under `core/freeda_core/ihsan_demo/` and its offline persona runtime under `core/freeda_core/ihsan_personas/`. The demo has synthetic project packs, a bounded source reader, a deterministic persona journey and a standalone dashboard. It is engagement demo material, not production Ihsan runtime configuration.

## 2. Quick reference

| Item | Current structure |
|---|---|
| Workspace layout | Root virtual workspace; members `core/`, `app/`, `freeda-cli/`; `uv.lock` present. |
| Python | Python 3.12, project `.venv`; core is platform-independent, app is macOS-targeted. |
| Desktop entry | `freeda wake`, `freeda wake mini\|full\|dashboard\|workspace\|agent`; app scripts include `freeda-orb` (`freeda_app.surfaces.freeda:main`) and `freeda-server` (`freeda_app.bridges.freeda_server:main`). |
| Terminal agent | `freeda agent`; implementation under `app/freeda_app/cli/` and `app/freeda_app/surfaces/terminal.py`. |
| CLI | `freeda-cli/`; entry point `freeda = freeda_cli:main`, plus `pyclaw-use`. |
| Phone app | `freeda-mobile/expo-freda-mobile/`; Expo Router app, bridge over WebSocket. |
| Mobile bridge | `app/freeda_app/bridges/mobile_bridge*.py`; split into port, requests, chats, history, modes, paging, loops and transcription helpers. |
| Telegram bridge | `app/freeda_app/bridges/telegram_bridge.py`; runs inside the mobile-bridge process. |
| Hosted core | `app/freeda_app/bridges/freeda_server.py`; headless bridge turn loop, gated by `FREEDA_HOSTED_CORE`. |
| TV app | `freeda-tv/`; Expo/react-native-tvos launcher and media surface. |
| App package | `app/freeda_app/`: `surfaces/`, `bridges/`, `runtime/`, `tools/`, `integrations/`, `workers/`, `shared/`, `cli/`, `data/`, `assets/`. |
| Core package | `core/freeda_core/`: memory/session/policy modules plus `career/`, `coding_agents/`, `ihsan_demo/`, `ihsan_personas/`. |
| Ihsan demo | `core/freeda_core/ihsan_demo/`: fixture tenant, authority gate, workflows, persona journey, project packs, dashboard, optional writer/scan loop. |
| Ihsan personas | `core/freeda_core/ihsan_personas/`: controlbook, personas, skills, authority, registers, audit, workbook, workflows, deterministic model adapters. |
| Tests | `tests/`: 158 `test_*.py` files. Full suite at scan: **1,863 passed / 1 known unrelated calendar failure**. |
| CI | `.github/workflows/ci.yml`: ruff + file-length ratchet + `compileall`; macOS pytest; phone/TV typecheck and Expo lint; repository guards. |
| Configuration | `app/freeda_app/data/freeda.modes.json`, `freeda_tools.json`, `freeda.prompts.json`; local runtime/secret files remain outside tracked source. |
| Decisions | `docs/decisions/`: 244 numbered records; highest at scan is `0250`. |

## 3. Architecture

### 3.1 Main interaction paths

```mermaid
flowchart TD
    User --> Desktop[freeda_app.surfaces: orb / mini / workspace / media / terminal]
    User --> Phone[Expo phone app]
    User --> Telegram[Telegram]
    User --> TV[Freeda TV app]
    Phone <-->|WebSocket| Bridge[freeda_app.bridges.mobile_bridge]
    Telegram <--> Bridge
    Hosted[freeda_app.bridges.freeda_server] --> Bridge
    Desktop --> Assistant[freeda_app.runtime.assistant]
    Bridge --> Assistant
    Assistant --> Surface[freeda_app.shared.surface]
    Assistant --> Brains[freeda_app.runtime.brains]
    Brains --> Core[freeda_core: access, policy, memory, sessions]
    Brains --> Client[freeda_app.runtime.local_qwen_client]
    Client --> PyClaw[PyClaw tools/providers]
    Client --> Code[freeda_app.runtime.code_backend]
    Code --> Coding[freeda_core.coding_agents]
    Code --> OpenCode[OpenCode]
    Code --> Codex[Codex]
    Code --> Copilot[Copilot]
    Desktop --> Media[freeda_app.surfaces media + media_store]
    Phone --> Media
    TV --> Media
    CLI[freeda-cli] --> Backends[local server / brains / code accounts]
    CLI --> Desktop
```

### 3.2 Application package (`app/freeda_app/`)

| Area | Responsibility |
|---|---|
| `surfaces/freeda*.py`, `mini_orb*.py`, `orb_widget.py` | Desktop composition, frameless windows, big/mini orb and widgets. |
| `surfaces/workspace*.py`, `wsapi_*.py`, `workspace_homefeed*.py` | Workspace window, Home view, project/session browsing, approvals, Home widgets and Ihsan demo surface. |
| `surfaces/media_*.py`, `music_player.py`, `video_player.py`, `radio_player.py`, `movie_providers*.py`, `tv_radio.py` | Media hub, players, resolution and TV radio. |
| `surfaces/terminal.py`, `surfaces/main.py`, `cli/agent*.py`, `cli/freeda_tui.py` | Freeda Terminal, terminal UI and agent loop. |
| `bridges/mobile_bridge*.py`, `telegram_bridge.py`, `freeda_server.py` | Phone WebSocket bridge, Telegram, hosted core. |
| `runtime/assistant.py`, `context.py`, `surface.py`, `router.py`, `cost.py` | Turn lifecycle, modes, per-device surfaces, routing and usage. |
| `runtime/brains*.py`, `local_qwen_client.py`, `lqc_*.py` | Brain chains, key pools, providers, streaming and context. |
| `runtime/code_backend*.py`, `codex_agent.py`, `copilot_agent.py`, `opencode_*.py`, `codex_accounts.py` | Code-mode backends, handoff, locks, permissions and native accounts. |
| `runtime/live_turn*.py`, `turn_recovery*.py`, `approvals.py`, `approval_relay.py` | Cross-process live turns, recovery, approval broker and relay. |
| `runtime/freeda_sessions*.py`, `reasoning_store.py`, `prompt_store.py`, `usage_metrics.py`, `attachments.py` | Session/transcript stores and turn data. |
| `tools/` | Tool implementations: memory, recall, working, skills, sessions, calendar, reminders, notifications, tasks, brief, reflection, system, app control, code tasks, mode, meta. |
| `integrations/` | Gmail/Outlook/M365, Brevo, Exa/web, Jira, calendar, M-PESA, career browser, media and song metadata, TV/mobile clients. |
| `workers/` | Dictation, mobile transcription, lyric search and native notifications. |
| `shared/` | App control, terminals, recent updates/notices, git helpers, icons, macOS and window helpers. |
| `data/`, `assets/` | Committed modes/tools/prompts JSON and HTML/CSS/JS assets used by the surfaces. |

### 3.3 Core package (`core/freeda_core/`)

| Area | Responsibility |
|---|---|
| Principals/policy | `access.py`, `policy.py`, `agents.py`, `bridge_token.py` — principal resolution, grants, narrowing, bridge auth. |
| Memory and sessions | `mem*.py`, `memory_files.py`, `archive*.py`, `recall.py`, `retrieve.py`, `consolidate.py`, `segment.py`, `extract.py`, `inject.py`, `snapshot.py`, `working.py`, `redact.py`, `session_model.py`, `sessions_store.py`, `reflection.py`, `status.py`, `audit.py`. |
| Planner/stores | `tasks.py`, `calendar.py`, `reminders.py`, `notifications.py`, `brief.py`, `ak5.py`. |
| Model registry | `models.py` — model roles/capabilities used by routing. |
| Coding | `coding_agents/` (`base.py`, `opencode.py`, `codex.py`, `copilot.py`), `codetools.py`, `compaction.py`, `compaction_summary.py`, `opencode_abort.py`, `skill_match.py`. |
| Career | `career/`: profile, search, score, tailor, briefing, daily, inbox, insights, link, answers, store. |
| Ihsan demo | `ihsan_demo/`: fixtures, mock M365 tenant, classification/DLP, authority gate, workflows, audit, dashboard, Home wiring, optional live/scan/writer, `persona_journey.py`, `project_packs.py`. |
| Ihsan personas | `ihsan_personas/`: controlbook, personas, skills, authority, registers, audit, safety, mock integrations, workbook, workflow handlers, deterministic model interface. |
| Paths/system | `paths.py`, `sysinfo.py`, `keep_awake.py`. |

### 3.4 CLI, phone, TV and supporting packages

- **`freeda-cli/`** — parser (`freeda_cli.py`), config/state, backend detection/power, status, wake/agent/workspace lifecycle, logs, OpenCode lifecycle, code brain, brains, Codex, Copilot, usage and standalone media.
- **`freeda-mobile/expo-freda-mobile/`** — Expo Router routes in `src/app/`, components in `src/components/`, protocol helpers in `src/lib/`, hooks in `src/hooks/`.
- **`freeda-tv/`** — Expo TV app with launcher under `src/launcher/` and media surface in `src/*.tsx`; native `android/`/`ios/` folders are generated by `expo prebuild`.
- **`scripts/`** — evals (`eval_memory.py`, `eval_recall.py`), file-length ratchet, probes and utilities.
- **`docs/`** — spec, plans, status (`IMPLEMENTATION_PLAN.md`), decisions, changelog, incidents, Ihsan engagement documents and this atlas.
- **`tests/`** — pytest suite and `tests/harness/`.

## 4. Modes, brains and code backends

Modes are declared in `app/freeda_app/runtime/context.py` and owned per device by `app/freeda_app/shared/surface.py`. The Mac surfaces share one mode; phone, TV, terminal and Telegram are their own devices. `freeda.modes.json` owns mode labels/visibility, per-mode tier, tool allowlists and model names; `freeda_tools.json` holds tool metadata.

| Mode | Model path | Structure |
|---|---|---|
| `chat` | `base` brain | Memory/recall, web, media, email, M-PESA, meta. |
| `plan` | `think` brain | Read-oriented filesystem, working memory, recall. |
| `work` | `think` brain | Full configured tool set. |
| `code` | `code` brain via selected backend | Freeda tools are not passed; the coding backend owns file/shell tools. |
| `terminal` | Terminal agent loop | Shell/file tools in Freeda Terminal. |
| `research`, `review` | read-only tiers | No write tools. |
| `guest`, `ambient` | cheap/plain | Guest is chat-only; ambient is hidden/tool-less. |
| `voice` | fast tier | Chat tools tuned for speech. |

Brains (`base`, `think`, `code`) hold ordered provider/model/key candidate chains in `~/.freeda/config.json`; failures cool candidates and promote the next. Code backends (`opencode`, `copilot`, `codex`) share one Freeda conversation but keep native sessions; `code_backend.py` owns selection, per-folder locks and handoff.

## 5. Configuration and runtime state

| Source | Purpose |
|---|---|
| `.env`, `freeda.secrets.json*` | Ignored local environment and provider/key material; examples are tracked. |
| `app/freeda_app/data/freeda.modes.json` | Committed modes/models configuration. |
| `app/freeda_app/data/freeda_tools.json` | Editable tool registry and per-mode tool allowlists. |
| `app/freeda_app/data/freeda.prompts.json` | Prompt templates/configuration. |
| `freeda.config.example.json`, `freeda-cli/freeda.config.json` | Local backend/server configuration templates and CLI config. |
| `~/.freeda/` | Runtime state: brains, sessions indexes, live turns, approvals relay, logs, code backend settings, principal roots. |
| `~/.freeda/principals/<pid>/` | Per-principal archive, working memory, memory files, reflections, briefs and owner stores. |
| `~/.pyclaw/` | PyClaw config, modes/skills catalogs and session journals. |
| `~/.config/office-connect/token.json` | Microsoft 365 Graph token (outside `$FREEDA_HOME`). |
| `recall/aimemory.db` | Long-term recall database. |
| `freeda.secrets.json` | Canonical ignored key store; never commit or print. |

## 6. Build, run and verification

- Install workspace: `uv sync --all-packages` (CI uses `uv sync --frozen --all-packages`).
- Tests: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- Evals: `.venv/bin/python scripts/eval_memory.py` and `.venv/bin/python scripts/eval_recall.py`.
- Desktop: `freeda wake`, `freeda wake mini|full|dashboard|workspace|agent`; CLI entry point `freeda`.
- Phone: install/start in `freeda-mobile/expo-freda-mobile/`, then run the mobile bridge; set a private token.
- TV: install/typecheck in `freeda-tv/`, then `freeda tv install|connect|status`.
- CI jobs: Python static checks (ruff, file-length ratchet, `compileall`), macOS pytest, phone/TV typecheck + Expo lint, repository guards.
- Ihsan demo on this branch:
  - `PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo`
  - `PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --personas`
  - `PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --dashboard`
  - `PYTHONPATH=core:app:freeda-cli .venv/bin/python -m freeda_core.ihsan_personas --acceptance`

At scan time the full suite reported **1,863 passed / 1 known unrelated time-of-day calendar failure**; evals were **41/41** and **11/11**. Treat these as dated observations, not guarantees.

## 7. Current repository shape and risks

- **Package layout:** tracked application code is under `core/freeda_core/` and `app/freeda_app/`; the root is virtual. Do not revive old root-module import paths.
- **Branch context:** this atlas was refreshed on `feat/ihsan-persona-controlbook`, 168 commits ahead of local `main` (`b66c3ff`) and 12 ahead of its remote. Check `git status`/`git log main..HEAD` before treating branch content as merged.
- **Worktrees:** several feature branches are checked out in separate worktrees; do not assume a branch is free to move or delete.
- **Ihsan docs lag:** the implementation plan and dashboard now use three synthetic projects, while `IHSAN_PERSONA_DEMO_SCENARIO.md` still describes the earlier single Mogadishu dossier. The code is the structural source of truth.
- **Untracked material:** confidential Ihsan `.docx` sources and several local prototype/bundle artifacts remain untracked; they are not part of the tracked layout and must not be committed without approval.
- **Runtime limits:** provider credentials, local models, live UI and network integrations were not exercised for this structural refresh.
- **CI vs local:** CI runs the pytest suite on macOS and static checks on Linux; Windows and non-macOS desktop behavior are not covered by the app package's target assumptions.

## 8. File index

### Application package (`app/freeda_app/`)
- `surfaces/` — desktop orb/mini/workspace/media/terminal surfaces and `wsapi_*` bridges.
- `bridges/` — mobile, Telegram, hosted server.
- `runtime/` — assistant turns, modes, brains/client, code backends, recovery, approvals, sessions and usage.
- `tools/` — agent tools (memory, recall, skills, planner, calendar, notifications, system, code tasks, etc.).
- `integrations/` — email, calendar, M365, M-PESA, career, media, search, Jira and TV/mobile clients.
- `workers/`, `shared/` — transcription/dictation, notifications, git/app/system helpers.
- `data/`, `assets/` — committed JSON configuration and web assets.

### Core package (`core/freeda_core/`)
- Memory/session/policy modules (`access.py`, `policy.py`, `mem*.py`, `archive*.py`, `recall.py`, `retrieve.py`, `sessions_store.py`, `live_turn`-adjacent stores).
- Planner/stores (`tasks.py`, `calendar.py`, `reminders.py`, `notifications.py`, `brief.py`, `ak5.py`).
- `coding_agents/` — OpenCode, Codex and Copilot adapters.
- `career/` — career-agent modules.
- `ihsan_demo/` — fixture tenant, authority/DLP, workflows, dashboard, persona journey, project packs, optional writer/live/scan.
- `ihsan_personas/` — controlbook, personas, skills, authority, registers, audit, workbook and deterministic model interface.
- `paths.py`, `sysinfo.py`, `keep_awake.py` — paths, diagnostics and system helpers.

### CLI, apps and docs
- `freeda-cli/` — `freeda` command modules and packaging.
- `freeda-mobile/expo-freda-mobile/` — phone app.
- `freeda-tv/` — TV app.
- `tests/` — pytest suite and harness.
- `scripts/` — evals and repository checks.
- `docs/decisions/`, `docs/ihsan/`, `docs/CHANGELOG.md`, `docs/IMPLEMENTATION_PLAN.md`, this atlas.