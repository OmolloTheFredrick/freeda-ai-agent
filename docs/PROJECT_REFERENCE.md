# Freeda — Project Reference

**Date:** 2026-12-19 · **Basis:** direct reading of module docstrings, `freeda_tools.json`, `requirements.txt` and the plan documents on branch `docs/project-reference` · **Companions:** `IMPLEMENTATION_PLAN.md` (status), `docs/PROJECT_ATLAS.md` (older structural map), the master plan and track plans.

This document is a **structural reference**: what each part of the project is, what it uses, and how the parts connect. It is not a status document — status lives only in `IMPLEMENTATION_PLAN.md`. Where this file and the code disagree, the code wins (verify, then record in `docs/decisions/`).

---

## 1. What Freeda is

Freeda is a personal AI agent and assistant for macOS (Python 3.12, `.venv`), built as several cooperating processes:

- a **desktop app** of frameless pywebview windows (orbs + widgets),
- a **terminal agent** CLI,
- a **mobile bridge** (WebSocket server for the phone app),
- a **Telegram bridge**,
- a **hosted server** variant (headless, behind `FREEDA_HOSTED_CORE`),
- **media surfaces** (radio, music, video, movie players, an Android-TV client),
- the **`freeda` CLI** (`freeda-cli/`) that manages the local model server, surfaces and brain/key rotation.

The agent loop itself is built on **PyClaw** (`pyclaw`, installed editable from GitHub), which provides `run_agent`, session management and the `BaseTool` contract every tool implements.

## 2. The agent core

### 2.1 Turn pipeline

| Piece | File | What it does |
| --- | --- | --- |
| Terminal agent | `agent.py` | CLI entry. Wires all tools into the PyClaw loop (Jira, email, Exa, memory tiers, working memory, recall, skills, media, M-PESA, career, apps). |
| Desktop turn | `assistant.py` | One orb turn: mode routing, reasoning activity log, markdown rendering, TTS (`audio_client` fish-audio, `pyttsx3` fallback), the `OrbApi` JS bridge. |
| Mode logic | `context.py` | Five modes — **chat** (memory read only), **plan** (read-only + recall + working memory), **work** (full toolset), **terminal** (device mode), **code** (no Freeda tools; the coding agent owns the folder). Owns `MODE_TOOL_NAMES`, `MODE_TIERS`, per-turn cost `BUDGET`, and live-reloadable tool config from `freeda_tools.json` (override `~/.freeda/tools.json`). |
| Policy gate | `freeda_core/policy.py` | Single decision function "may this principal use this tool in this mode?": mode allowlist → role allow/deny → principal overrides → agent-tier grant. First denial wins. |
| Principals | `freeda_core/access.py` | `resolve_principal` turns a surface + credentials into a Principal (owner/partner/family). Owner-only compatibility mode when `config/access.toml` is absent. |
| Prompts | `prompts.py`, `prompt_store.py`, `freeda.prompts.json` | System prompts; stable prefix invariant (spec). |

### 2.2 Model routing — three layers

1. **`brains.py`** — three brains: **base** (chat, widget summaries, session titles), **think** (plan/work tool loop), **code** (the model OpenCode runs). Each brain owns an ordered chain of provider+model+key candidates; a failing candidate is cooled down and the next promoted, persisted to `freeda.secrets.json` (git-ignored) or `opencode.json`. Providers carry key pools (`apiKeys`), so one brain falls through several keys. Cooldowns persist in `~/.freeda/brain_state.json`. Deliberately dependency-free so the CLI can manage it. Managed by `freeda brain …` commands (`freeda-cli/freeda_cli_brain.py`).
2. **`router.py`** — per-turn routing on top: **escalation** after a run of failed tool calls (`escalate_to` per mode) and **downgrade** of trivial prompts to the `fast` tier. Config-only, conservative by design.
3. **`freeda_core/models.py`** — the model registry: roles `main / fast / deep / utility / vision / code` with metadata (window, endpoint kind, tool/vision capability, cost). Roles resolve through brain chains; `pick` skips models whose endpoint has no adapter yet (e.g. Responses API).

Providers in use: local **MLX** server (Qwen, Apple Silicon), **TokenHarbor**, **OpenRouter** free tier, **Codex**, **GitHub Copilot**. Cost tracking in `cost.py`, `usage_metrics.py`.

### 2.3 Local inference

- `freeda-cli` starts an **mlx-openai-server** serving a local Qwen MLX model (OpenAI-compatible API on `127.0.0.1:8000`); config in `freeda.config.json`.
- `mlx-whisper` / faster-whisper for voice transcription (`transcribe_mobile.py`, run as a separate interpreter so the bridge never imports the ASR stack).
- `local_qwen_client.py` — client for the local server; news summaries always use it regardless of provider.

## 3. Memory architecture (tracks M0–M7, phase 4–7 of the base plan)

The distinguishing subsystem. Everything is per-principal; the databases are physically separate per principal, so isolation is structural rather than a filter.

| Tier | Module | What it is |
| --- | --- | --- |
| M0 working | `freeda_core/working.py`, `working_tools.py` | Per-session markdown notebook (Goal/Decision/Open/Done entries) at `principals/<pid>/working/<session>.md`. |
| — archive | `freeda_core/archive.py` | Every turn of every transcript copied, **redacted**, into per-principal `archive.db` (SQLite + FTS5). Single writer; idempotent ingest on `(session, segment, seq)`. |
| M2 long-term | `freeda_core/mem.py`, `memory_tier_tools.py` | Typed items (fact/preference/lesson/event/intent/project_note) in the same `archive.db` with FTS mirror, provenance, status lifecycle (proposed/active/superseded/stale/rejected/done), salience and usage counters. Tools: `remember`, `recall`, `memory_update`, `memory_inspect`, `forget`, inbox list/resolve, snapshot, chronicle. |
| M3 retrieval | `freeda_core/retrieve.py` | Pre-turn cross-tier injection: candidates from long-term, firing intents, episode summaries, skill matches; ranked `match × recency × usefulness × tier weight`; one `[Relevant memory]` block appended to user input (never the system prompt); strict time/character budget; fail-silent. |
| M4 extraction | `freeda_core/extract.py` | Rule-based, model-free: "remember that…" → active item; corrections supersede the recalled item; decisions → working memory. |
| M5 consolidation | `freeda_core/consolidate.py` | On `working_done`/compaction: promotes durable working items into long-term, writes one event memory, archives the notebook. Idle decay pass: salience fade, stale marking, near-duplicate merge. |
| M6 skills | `skill_tools.py`, `freeda_core/skill_match.py` | Procedural memory: markdown catalogs (global `~/.pyclaw/freeda_skills.md`, per-project `.freeda/skills.md`). Drafts need explicit promotion; only id + "use when" lines injected; execution history in `freeda_skill_history.jsonl`; matching suggests skills per turn. |
| M7 episodes | `recall_tools.py`, `freeda_core/segment.py` | Session search/recall/read over the archive. Segments are journal files (one JSON record per line) so rotation never rewrites history; turn pointers `sid#segN#41-44` survive rotation. |
| Memory files | `memory_file_tools.py` | Curated markdown stores: master (user facts), self (Freeda's identity), relationships, contacts. |
| Compaction | `freeda_core/compaction.py`, `compaction_tools.py` | Cheapest-first: trim tool outputs → summarise older turns keeping recent tail verbatim → copy pinned decisions verbatim. Keeps the local model's prefix/KV-cache warm. |
| Snapshot | `freeda_core/snapshot.py` | On-demand memory snapshot + project chronicle, cached with exact invalidation; never built from proposed/rejected/tainted rows. |
| Redaction | `freeda_core/redact.py` | Secret patterns applied at ingest; `scan` reports counts only. |
| Audit | `freeda_core/audit.py` | Append-only `audit.jsonl`: ids, counts, hashes — never content. |
| Inject guard | `freeda_core/inject.py` | Recognises and strips injected blocks (`[Relevant memory]`, `[Working memory]`, hand-overs) so they are never persisted or re-injected. |

Supporting evals: `scripts/eval_memory.py`, `scripts/eval_recall.py`.

## 4. Sessions, live turns, approvals

- **`freeda_core/session_model.py`** — two indexes: `sessions.json` (chat) and `code_sessions.json` (projects); the workspace shows one chat per principal and one project session per folder.
- **`live_turn.py`** — cross-process journal `~/.freeda/live/<principal>/<session>.jsonl`, append-only, seq-numbered. Any surface recovers a turn after reconnect; per-principal files mean one person's prompt can never surface in another person's window.
- **`turn_recovery.py`, `turn_recovery_component.py`, `preview_turn_recovery.py`** — recovery of timed-out turns (a 600 s UI error does not prove the run stopped).
- **`approvals.py`** — in-process broker: a mutating tool calls `request_approval` and waits. Fallback order: UI sink → interactive TTY → **denied**. Never silently approved; denies when there is no UI and no TTY.
- **`approval_relay.py`** — file-based relay under `~/.freeda/approvals/` so a card raised in one process (bridge) is answered on whichever surface owns the live turn (desktop/phone/telegram).

## 5. Surfaces

| Surface | File(s) | Notes |
| --- | --- | --- |
| Desktop launcher | `freeda.py` | Frameless always-on-top pywebview windows: big orb, mini launcher orb (`mini_orb.py`), clock/weather, system metrics, Jira, news (RSS + local-Qwen summaries), recent work. Wake modes: none/mini/full/dashboard. |
| Workspace | `workspace.py`, `workspace_home.html` | Full window: chat, approval cards, Home view (reminders, notifications, calendar, tasks, inbox widgets). |
| Terminal UI | `freeda_tui.py`, `main.py`, `terminal.py`, `terminals.py` | The Freeda terminal's own agent loop (device mode). |
| Mobile bridge | `mobile_bridge.py` | aiohttp + websockets on port 18789. Token auth (`freeda_core/bridge_token.py` — env or `state/bridge_token`, rate-limited handshakes, refuses to start without one). Holds a macOS `caffeinate` assertion (`freeda_core/keep_awake.py`). SIGHUP in-place re-exec restart, same PID. Hosts the M-PESA ingestion API on PORT+1, Telegram bot, reflection loop, notice/banner loop. |
| Hosted server | `freeda_server.py` | H0: the bridge turn loop as a plain headless server behind `FREEDA_HOSTED_CORE`; loopback only until H1/H2 (accounts, TLS). |
| Telegram | `telegram_bridge.py` | Partner/family access with per-principal isolation. |
| Media | `media_core.py` (shared HTML shell), `music_player.py`, `video_player.py`, `media_player.py`, `radio_player.py`, `tv_radio.py`, `movie_providers.py`, `ytsearch.py` | yt-dlp powered; one shared play-history store across all devices (`media_store.py`). |
| TV client | `freeda-tv/` | React-Native/Expo Android-TV app. |
| Phone app | `freeda-mobile/expo-freda-mobile` | Expo mobile client for the bridge. |
| CLI | `freeda-cli/` | `freeda` command: `power up/down`, `wake [mini|full|dashboard|workspace|agent]`, `restart [surface]`, `brain …` (chains, keys, health, rotation), `codex …`, `copilot`, `status`, `detect`, `logs`, per-surface restart. In-place restart = SIGHUP + `os.execv`, same PID, window geometry remembered in `~/.freeda/<surface>-window.json`. |

## 6. Coding agents (track C1–C6)

- **`freeda_core/coding_agents/`** — one `CodingAgent` interface (`base.py`) with three adapters: `opencode.py`, `codex.py`, `copilot.py`. Contract types: `CodeTask`, `CodeResult`, `Capabilities`, permission/sandbox mapping, mutation markers.
- **`code_backend.py`** — backend selection (`~/.freeda/code_backend.json`), the **per-folder lock** (two agents never edit one tree), one canonical conversation across backends with **handoff replay** when switching agent (`code_sessions.json` tracks what each backend has seen).
- Backends: **OpenCode** (`opencode run` subprocess), **Codex** app-server, **GitHub Copilot** SDK (`github-copilot-sdk`). Tests use scripted fakes, never live calls against real projects.
- `freeda_core/codetools.py`, `code_task_tools.py`, `opencode_permissions.py`, `opencode_model.py` — supporting machinery.
- `FREEDA_CODE_NATIVE` gates the native path (off by default).

## 7. Tools registry

90 tools in `freeda_tools.json` (each with a `/cmd` alias and source module). Families:

- **Filesystem/exec**: read, write, edit, apply_patch, ls, grep, find, exec, process (background sessions), subagents.
- **Web**: web_search, web_fetch, simple_web_search, exa_search/exa_fetch/exa_agent (`exa_tool.py`).
- **Memory**: 19 tools across memory_file/memory_tier/memory/working families plus recall, compaction, session tools.
- **Skills & meta**: skill_read/add/used, skill_suggest/stats, list_all_tools, list_all_skills.
- **Integrations**: jira_search/get/create, email (Gmail conversations + Brevo one-off sends, all confirmed), mpesa_transactions, office (M365, planned), calendar, career (5 tools), browser (Playwright).
- **Desktop/system**: app control (`apps.py`, `app_tools.py` — open/close/focus macOS apps), clipboard, screenshot, system_diagnostics (`freeda_core/sysinfo.py` — single source of truth for CPU/mem/disk/GPU/thermal/battery), notifications, reminders, tts, mode switching.
- **Planner/briefing**: task_planner, brief, recent_updates (one digest of news/Jira/email/work/banking), reflection, status, identity.

Registry documentation convention: `docs/TOOLS.md` (per-tool: what it does, wiring, gate, tests, UNKNOWNs).

## 8. Integrations in detail

### 8.1 M-PESA (`freeda_app/integrations/mpesa_*.py` since 2026-12-19, `docs/MPESA_SMS_PLAN.md`)
SMS parsing (`mpesa_parser.py`), local store, balance tracking across M-PESA/Pochi/KCB M-PESA/M-Shwari/ZIIDI, iOS backup ingestion (`mpesa_ios_backup.py`), phone-forwarded SMS gateway (`mpesa_gateway.py`). The agent tool is read-only.

### 8.2 Career agent (`freeda_core/career/`, `career_tools.py`, `career_browser.py`)
Modules: profile (CV + preferences), search, score, tailor, briefing, daily, inbox, insights, link, answers, store. Playwright browser automation for applications. Owner-only, behind `FREEDA_CAREER`; every write is approval-gated.

### 8.3 Mail / calendar / tasks
- `gmail_client.py`, `gmail_inbox.py`, `brevo_client.py`, `email_tool.py`, `email_providers.py`, `outlook_inbox.py`, `m365_mail.py`/`m365_calendar.py`/`m365_session.py` (M365 track planned/partial).
- `freeda_core/calendar.py` — events plus an **agenda that reuses** reminders and tasks at render time (never copies rows).
- `freeda_core/tasks.py` — goals + tasks planner; completing a recurring task advances its due time rather than closing it. AK5 extension (`freeda_core/ak5.py`) adapts the external AK5 CLI, credentials stay in AK5, shell-free, behind `FREEDA_AK5`.
- `freeda_core/reminders.py`, `freeda_core/notifications.py` — small owner-managed 0600 JSON stores feeding Home widgets.

### 8.4 Other
- `github.py`, `gitkit.py` — git/GitHub helpers. Jira: `freeda_app/integrations/jira_client.py` + `jira_tools.py` (since 2026-12-19), `jira_widget.py` surface. `rss.py`, `news_widget.py` — news. `weather_widget.py`, `display_time.py` — widgets. `dictate.py` — dictation. `lyric_search.py`, `song_info.py` — music metadata. `ide.py` — IDE integration. `mcp_stdio.py` — MCP stdio plumbing.

## 9. Background intelligence (jobs propose; they never ask)

- **`freeda_core/reflection.py`** — daily owner-only reflection grounded in evidence: turn archive, git log of the active project, shared media history, long-term memory, tool calls, working notebook. One file per local day (`Africa/Nairobi`), idempotent, with a JSON sidecar.
- **`freeda_core/brief.py`** — deterministic 08:00 EAT daily brief (approvals, inbox, calendar, career, yesterday's reflection). No model call; degraded-line fallback per section; behind `FREEDA_DAILY_BRIEF`.
- **`freeda_core/status.py`** — the owner-set shared status line ("what is Fred doing?"), the deliberate exception to per-principal memory isolation.

## 10. Key dependency groups (`requirements.txt`)

- **Agent/protocol**: pyclaw (editable, GitHub), openclaw-py, openai, fastmcp/mcp, github-copilot-sdk.
- **Local ML**: mlx, mlx-lm, mlx-openai-server, mlx-whisper, mlx-audio, mlx-embeddings, mlx-vlm, torch, transformers, spacy, fastembed, onnxruntime, sentencepiece, tiktoken, faster-whisper (transcription), librosa/sounddevice/soundfile/miniaudio (audio).
- **Voice**: pyttsx3, fish-audio-sdk, phonemizer-fork, espeakng-loader, misaki.
- **Desktop**: pywebview, pyobjc (full framework suite — deep macOS integration), pyperclip.
- **Server**: fastapi, starlette, uvicorn, aiohttp, websockets, sse-starlette, bottle, kui.
- **Data**: sqlite (stdlib), redis/fakeredis, diskcache, pandas, pydantic v2.
- **Integrations**: google-api-python-client + auth, Authlib/joserfc, requests, httpx, beautifulsoup4, yt-dlp, playwright, lyricsgenius, adb_shell/androidtv/pure-python-adb (TV control).
- **Media/creative**: opencv-python, pillow, matplotlib, mflux, av.
- **Scheduling/misc**: APScheduler, cronsim, python-dateutil, keyring, psutil, rich, typer/cyclopts/click, prompt_toolkit, tree-sitter.
- Dev: pytest only (`requirements-dev.txt`); lint config in `ruff.toml`; `pytest.ini`.

## 11. State layout (runtime, outside the repo)

- `~/.freeda/` — config, brain_state, sessions indexes, live-turn journals, approvals relay, window geometry, pidfiles, logs, code backend settings.
- `~/.freeda/principals/<pid>/` — per-principal roots: `archive.db`, working notebooks, memory files, reflections, briefs, tasks/reminders/notifications/calendar JSON (0600).
- `~/.pyclaw/` — pyclaw config, freeda_modes, skills catalog, skill history.
- `freeda.secrets.json` (repo, git-ignored) — canonical key store. **Never committed or printed.**

## 12. Invariants (from Spec v3 — the authority)

1. Flags default off; flip only in a separate commit after acceptance; never remove a flag in the same release that flips it; flag-off path proven by regression test.
2. Principal isolation — non-owner never receives owner memory from any tool/search/snapshot/hand-over/sub-agent.
3. No self-escalation — nothing Freeda can call may edit policy, grants, rotation rules or provider config; typed chat is never an approval.
4. Taint — external content is untrusted; a tainted run can only propose, never commit to memory or self.
5. Stable prompt prefix; other context appended within budgets.
6. Jobs propose; they never open approval cards.
7. Approvals broker denies with no UI and no TTY.
8. Narrowing only — a sub-agent's grant is the intersection of its tier and its parent's (`freeda_core/agents.py`, phase 8).

## 13. Documentation system

- **Spec v3** — authority on concepts. **Master plan** — roadmap/order (W0–W15). **`IMPLEMENTATION_PLAN.md`** — the only status source. **Track plans** — detail per track (memory tiers, model routing, steering, rotation, self-development, career, vision, mobile launcher, reminders, Office 365, daily brief, AK5, home inbox, hosted, task planner, calendar, app control, voice fingerprint, M-PESA, turn recovery).
- **`docs/decisions/`** — append-only numbered decision records (highest at writing: 0203). One question per record; evidence or UNKNOWN.
- **`docs/CHANGELOG.md`** — what landed, linked to decisions/incidents. **`docs/INCIDENTS.md`** + `incident-evidence/`.
- Editing rules in `docs/AGENTS.md`: evidence or UNKNOWN, name the symbol not the line, never rewrite history, date time-sensitive claims, no secrets or personal details.

## 14. Workflow rules that shape the code

- `.venv/bin/python` only (Python 3.12); tests `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- The owner performs all restarts; agents report which process needs one.
- Never work on `main`; branches per phase (`feat/<id>-<slug>`); stage only task files.
- Tests isolated from the real approval broker; scripted fakes for subprocess backends; at most one trivial live call per backend in a scratch repo.
- Route checks (`freeda brain` health/usage) before and during long tasks.

## 14b. Package layout

Since 2026-12-20 the repository is a **uv workspace**: the packages live in
member directories — `core/freeda_core/`, `app/freeda_app/`, `freeda-cli/` — each
with its own `pyproject.toml`; the root `pyproject.toml` is the virtual workspace
root. `uv sync --all-packages --all-extras` builds the full environment; pip users
install the compiled layers in `requirements/` (see `requirements/README.md`).
Import paths are unchanged (`freeda_core.…`, `freeda_app.…`).

Since 2026-12-19 (`feat/repo-structure`): **the root holds zero loose Python modules.**
Every former root module lives in the installable `freeda_app` package:

- `freeda_app/surfaces/` — the pywebview surfaces: `freeda.py` (orb launcher),
  `workspace.py`, `workspace-improved.py`, orbs and widgets, media players,
  `terminal.py`, `ide.py`, `github.py`, `notes.py`, `tv_radio.py`
- `freeda_app/bridges/` — `mobile_bridge.py`, `telegram_bridge.py`, `freeda_server.py`
- `freeda_app/workers/` — spawn-target workers: `transcribe_mobile.py`, `dictate.py`,
  `lyric_search.py`, `notify_helper.py`
- `freeda_app/cli/` — `agent.py` (the PyClaw terminal agent), `freeda_tui.py`
- `freeda_app/runtime/` — the turn machinery: `assistant.py`, `approvals.py`,
  `live_turn.py`, `context.py`, `router.py`, `brains.py`, `local_qwen_client.py`, ...
- `freeda_app/tools/` — the agent tool layer; `freeda_app/integrations/` — jira,
  gmail/brevo/m365, mpesa, career, media support, device clients
- `freeda_app/shared/` — surface/apps/macos helpers; `freeda_app/data/` — the JSON
  tool/mode configs as package data; `freeda_app/paths.py` — the repo-root resolver

Execution model: surfaces and workers still run as scripts (`python
freeda_app/surfaces/freeda.py` or through the `freeda` cli, which resolves them via
`package_file()`); console scripts exist for entries exposing `main()`
(`freeda-server`, `freeda-orb`). Intra-package imports are absolute throughout
because several modules are also loaded by path. `prototypes/` holds non-production
experiments, `scripts/` dev utilities and `scripts/icons/` the icon generators,
`tests/harness/` the standalone harness scripts, `assets/` production HTML.

## 15. Known weak points / cleanup

- The giant modules survive inside the package (`freeda_app/surfaces/workspace.py` ~10k lines, `workspace-improved.py` a parallel duplicate); splitting them is phase R4 slices 5+ in `docs/PYTHON_ROBUSTNESS_PLAN.md`. The flat-root problem itself is solved (2026-12-19): zero loose root modules.
- `docs/PROJECT_ATLAS.md` is structural-only and stale on status — this document supersedes it as the structural reference; the Atlas is kept for history.
- `requirements.txt` README note is stale: the file is now a full pinned lock (hundreds of packages), not "only iskg" as the README claims — README §Setup predates the lock.

---

*Maintenance: refresh structure when asked; never record status here — link to `IMPLEMENTATION_PLAN.md` instead. Corrections go through a decision record first.*
