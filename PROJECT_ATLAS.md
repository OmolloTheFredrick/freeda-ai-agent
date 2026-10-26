# Project Atlas: Freeda Desktop Widgets

> **Updated**: 2026-10-19
> **Source root**: `/Users/fredomollo/Documents/Agentic Work/techcrunch-widget`
> **Confidence**: High for the checked-in Python and CLI structure; local configuration and external provider behavior vary by machine.
> **Read time**: ~7 minutes

## 1. Executive Summary

This repository contains Freeda, a Python desktop assistant with a multi-window `pywebview` dashboard, a large and mini orb, Jira tools, local news summaries, recent-file search, and media controls. `freeda.py` is the composite app entry point. All interactive assistant routes use the default provider and model from `~/.pyclaw/pyclaw.json`; Brain and Work modes control tool access rather than provider selection. News summaries use the local OpenAI-compatible endpoint and model from `freeda.config.json` (with `FREEDA_LOCAL_*` overrides). PyClaw handles the assistant agent routes and native Jira search/read/create tools. The `freeda-cli/` package detects, starts, checks, and stops inference backends, and `freeda wake` launches `freeda.py` using the CLI's Python environment. Several older standalone widgets and four disconnected UI prototypes remain in the repository; cleanup candidates are catalogued in `REPOCLEANUP.md`.

## 2. Quick Reference (Agent On-Ramp)

| Item | Value |
|---|---|
| Primary language(s) | Python; UI pages are HTML/CSS/JavaScript strings embedded in Python. |
| Build command | No app build step. Install CLI from repo root with `python -m pip install --no-build-isolation -e ./freeda-cli`. |
| Test command | No automated suite or test runner configured. `test_jira.py` is a manual Jira connectivity check. |
| Main run command | `python freeda.py` for the composite dashboard; `freeda wake` starts/checks the configured backend and launches the dashboard. |
| Other entry points | `freeda detect/config/status/power up/power down`; `python agent.py`; `python youtube.py [music|video|both]`; standalone widgets and UI prototypes listed in §3.1. |
| Config files | `freeda.config.json` (local and ignored), `freeda.config.example.json`, `.env` (local), `requirements.txt`, separate `freeda-cli/pyproject.toml`, and user config under `~/.pyclaw/`. |
| Key environment variables | `FREEDA_LOCAL_BASE_URL`, `FREEDA_LOCAL_MODEL`, `FREEDA_TTS`, Jira variables, `RECENT_ROOT`; CLI also reads `FREEDA_BACKEND`, `FREEDA_HOST`, `FREEDA_PORT`, and `FREEDA_MODEL`. Full app inventory in §6. |
| External services | Configured local OpenAI-compatible model server (Qwen model files may be stored by LM Studio); configured PyClaw providers; Jira Cloud REST API; Open-Meteo; RSS feeds; YouTube via `yt-dlp`; optional OpenCode CLI. |

The root `requirements.txt` still pins only `iskg==0.4.12`; it is not a complete app dependency manifest. The CLI has its own `pyproject.toml` and no runtime dependencies, while the desktop app also needs packages such as `pywebview`, `requests`, `psutil`, `python-dotenv`, `pyttsx3`, `yt-dlp`, and PyClaw.

The repository has Git history and a separate distributable CLI package. No lockfile, Dockerfile, CI workflow, linter configuration, or automated test suite is currently tracked. Most application modules remain flat at the project root; the CLI is split into focused top-level modules inside `freeda-cli/`.

## 3. Architecture

### 3.1 Module Map

| Path | Responsibility and public interface | Dependencies / evidence |
|---|---|---|
| `freeda.py` | Composite desktop entry point; builds the screen layout and owns embedded clock/weather, system, Jira, and news pages plus polling loops. Public entry: `main()`. | Imports `cache`, `jira_client`, `recent_work`, `mini_orb`, `youtube` (aliased as media player), `assistant`, `orb_widget`, `LocalLMClient`, `webview`, `requests`, `psutil`, `dotenv`, `pyttsx3` (`freeda.py:19-55,2204-2346`). |
| `assistant.py` | Coordinates one assistant turn, route/mode selection, activity log, mini/big orb state, and speech. Public surfaces: `Assistant.ask`, `OrbApi`, `route_name`, `configure`. | Uses `mini_orb`, `local_qwen_client.ROUTES`, PyClaw-backed client, `pyttsx3` (`assistant.py:43-45,63-120,151-205,212-263,276-330`). |
| `local_qwen_client.py` | Widget model client; all interactive routes use the PyClaw default provider/model, while Brain and Work modes control tool access. One-shot news summaries stay on local Qwen. Emits normalized events and filters reasoning. Public class: `LocalLMClient`; errors: `APIError`; route table: `ROUTES`. | Reads provider/model from `~/.pyclaw/pyclaw.json` for interactive assistant routes; local summaries use `freeda.config.json` and `FREEDA_LOCAL_*`; dynamically loads sibling `agent.py`. |
| `agent.py` | PyClaw tool discovery/selection, model config, reasoning/event display, persistent REPL sessions, and OpenCode subprocess branch. Registers Jira search/get/create tools unconditionally in `select_tools()`. Public entry: async `main`; core `chat`, `discover_tools`, `select_tools`, `make_model`. | Imports PyClaw APIs, `jira_tools`, and Python stdlib; runs `opencode` CLI when configured (`agent.py:31-48,74-136,165-235,300-346,350-361,500-638`). |
| `freeda-cli/` | Separate installable CLI package. `freeda wake` ensures a backend is running and launches the desktop app; `detect`, `config`, `status`, `power up`, and `power down` operate backend lifecycle. | `pyproject.toml` exposes the `freeda` console command. The CLI should be installed in the same virtual environment as the desktop app so `wake` launches it with the right interpreter. Current working-tree module breakdown is listed in the file index. |
| `jira_tools.py` | Three native PyClaw `BaseTool` adapters: `jira_search` (JQL), `jira_get` (details/description/latest comment), and `jira_create` (explicitly requested issue creation). No MCP server required. | `requests`, PyClaw `BaseTool`/`ToolResult`, `jira_client`; direct Jira REST calls for get/create (`jira_tools.py:21-31,71-104,120-186,192-257`). Registered from `agent.py:48,233-235`. |
| `mini_orb.py` | Launcher-orb window stacking, focus/state logic, reasoning panel, and input API. Public hooks include `attach`, `set_state`, `set_log`, `set_reply`, `set_mini_focus`, `refresh_panel`, and `Api`. | `pywebview`; macOS AppKit/Quartz are used when available; wired to assistant and media dock by `freeda.py:2258-2271`; lifecycle code at `mini_orb.py:88-98,115-209,251-285,298-395`. |
| `orb_widget.py` | Provides the large orb HTML page and re-exports assistant bridge types. | Imports `assistant.OrbApi` (`orb_widget.py:1-4`). |
| `recent_work.py` | Bounded, periodic scan of a configured folder; presents recent files and Finder actions. Public functions include `scan_recent`, `attach`, `start`; bridge: `Api`. | Python filesystem/stat/subprocess/threading; defaults to `~/Documents` (`recent_work.py:20-57,95-163,441-531`). |
| `youtube.py` | Music/video player windows, resolution/search/playback, media dock and state. Public module aliases include `configure`, `open_music`, `open_video`, `handle_command`, `relayout_dock`; standalone `main`. | `webview`, `yt_dlp`, stdlib; module singleton `HUB` (`youtube.py:87-113,1453-1559,1868-1880,2055-2069`). |
| `cache.py`, `rss.py` | JSON summary-cache persistence and standard-library TechCrunch RSS parsing for standalone `main.py`. | Paths and interfaces: `cache.py:1-31`; feed URL, `Article`, parser: `rss.py:10-58`. |
| `main.py` | Separate small TechCrunch + Qwen desktop widget. Fetches five stories, summarizes them, caches by URL, and refreshes every 30 minutes. Public entry: `main`. | `webview`, `cache`, `LocalLMClient`, `rss`; flow: `main.py:1-22,313-396`. |
| `news_widget.py` | Another standalone RSS news window with category tabs, saved/favourite state, Qwen summaries, and periodic refresh. | `webview`, `cache`, `LocalLMClient`; `main` at `news_widget.py:656-685`; saved list and feed logic at `news_widget.py:39-108,395-500`. |
| `weather_widget.py` | Standalone clock/weather window and Open-Meteo poller. | `webview`, standard-library HTTP; `fetch_weather`, `weather_loop`, `main` (`weather_widget.py:53-96,336-393`). |
| `system_widget.py`, `metrics_widget.py` | Standalone system-metrics dashboards with polling and charts; substantially overlapping implementations. | `psutil`, `webview`, subprocess/system probes; entries `system_widget.py:40-153,725-897` and `metrics_widget.py:35-155,516-699`. |
| `jira_client.py`, `jira_widget.py` | Jira REST client and a separate Jira dashboard; the composite app has its own embedded Jira UI/poller. `jira_client` provides connection check, JQL search, and board issue fetch used by the widget and native Jira tool. | `requests`, `python-dotenv`; client calls and normalization: `jira_client.py:1-30,33-117,120-182`; standalone widget: `jira_widget.py:35-81,429-582,639-672`. |
| `recent_work_widget.py` | Older/standalone recent-files dashboard overlapping `recent_work.py`. | `webview`, filesystem and subprocess; `scan_recent`, `Api`, and `main` (`recent_work_widget.py:32-57,112-163,461-561`). |
| `github.py` | Standalone GitHub Manager UI prototype for tabs, filters, modal, Kanban moves, and toast messages. `main()` opens a separate debug window; the module explicitly says it has no backend or JS API and is not wired into Freeda. | `webview` only on the Python side; page loads Tailwind from a CDN. Prototype intent and no-backend statement: `github.py:1-10,33-35`; entry point: `github.py:930-957`. Its docstring's suggested command names `github_manager_widget.py`, which is not this file. |
| `ide.py` | Standalone CodeForge IDE mockup with embedded sample files, editor interactions, simulated run output, and an AI prompt panel. | `webview`; Tailwind and Prism assets load from CDNs (`ide.py:14-24`); sample tree and UI handlers: `ide.py:396-...`; debug-window entry point: `ide.py:716-743`. No Python JS bridge or editor backend is declared. |
| `jira.py` | Standalone Jira Client dashboard prototype with client-side tabs, filters, live-sync affordance, and board interactions; distinct from `jira_client.py` and `jira_widget.py`. | Python imports `sys` and `webview`; page uses Tailwind CDN (`jira.py:1-15`), UI handlers: `jira.py:415-453`, debug-window entry: `jira.py:462-489`. No Jira API bridge is connected in this module. |
| `notes.py` | Standalone Notes Manager prototype with front-end note filtering, quick-note creation, checkboxes, and toast messages. | Python imports `sys` and `webview`; page uses Tailwind CDN (`notes.py:1-14`), UI handlers: `notes.py:472-588`, debug-window entry: `notes.py:602-629`. No Python bridge or persistent storage is declared in this module. |
| `ytsearch.py` | Small `yt_dlp` search helper with CLI entry. | `yt_dlp`; `search_videos` and `__main__` (`ytsearch.py:1-8,61-75`). |
| `apply_freeda_patch.py`, `apply_mini_orb_patch.py` | Source-rewriting utilities that patch a target Freeda script. They contain replacement source and write the result to the target path. | `pathlib`, `shutil`, `sys`; write operations at `apply_freeda_patch.py:326-355` and `apply_mini_orb_patch.py:335-367`. |
| `test_jira.py`, `g4vtest.py`, `hello_iskg.py` | Small manual checks/experiments; not part of the composite startup flow. | `test_jira.py:1-38`; `g4vtest.py:1-13`; `hello_iskg.py:1-4`. |

`freeda.py.bak` and `freeda.py.bak2` are source snapshots, not entry points. `machine-specs.txt` records the target Mac/LM Studio setup. `.local/state/gh/` and `.venv/` are local environment/state directories and are excluded from the source map.

### 3.2 High-Level Diagram

```mermaid
flowchart LR
    User[User] --> CLI[Freeda CLI]
    CLI --> UI[Freeda pywebview windows]
    CLI --> Local[Configured OpenAI-compatible local server]
    User --> UI
    UI --> Assistant[assistant.py]
    Assistant --> Client[LocalLMClient]
    Client --> Local
    Client --> PyClaw[PyClaw agent and tools]
    PyClaw --> Providers[Configured model providers or OpenCode]
    PyClaw --> JiraTools[jira_tools.py]
    JiraTools --> JiraAPI[Jira Cloud REST API]
    UI --> Feeds[RSS and Open-Meteo]
    UI --> Jira[Jira REST API]
    UI --> Files[Recent files and JSON state]
    UI --> Media[YouTube media hub]
    Assistant --> Orb[Mini and large orb UI]
    User --> Prototypes[Separate GitHub, IDE, Jira, Notes demo windows]
    Prototypes -. no connected backend .-> UI
```

The four prototype windows above are separate entry points, not feature panels in `freeda.py`. Their mock “sync”, AI, issue, and note actions should not be treated as connected integrations.

### 3.3 Primary Execution Flow

```mermaid
sequenceDiagram
    participant U as User
    participant F as freeda.main
    participant A as Assistant.ask
    participant C as LocalLMClient.chat
    participant P as PyClaw or local model server
    participant JT as Native Jira tools
    participant J as Jira Cloud REST API
    participant O as Mini/big orb UI
    U->>F: Launch Freeda
    F->>F: Create windows, configure client, attach loaded handlers
    F-->>U: Start weather/system/Jira/news/recent-work workers
    U->>O: Submit prompt
    O->>A: ask(text, source)
    A->>O: Set thinking state and activity
    A->>C: chat(messages, route)
    C->>P: Direct local request or PyClaw tool run
    P->>JT: Call jira_search, jira_get, or jira_create when needed
    JT->>J: Authenticated REST request
    J-->>JT: Issue data / created issue key
    JT-->>P: Tool result
    P-->>C: Answer and normalized events
    C-->>A: Completion
    A->>O: Set speaking, reply, then idle after speech
```

Freeda’s `main()` computes window geometry, creates seven windows, configures assistant/media hooks, then binds `loaded` callbacks; `webview.start()` owns the UI lifecycle and a `finally` block signals the shared stop event (`freeda.py:2204-2271,2287-2345`). Loaded callbacks start weather, system, Jira, news, and recent-work threads (`freeda.py:2287-2324`).

An assistant turn is serialized by `Assistant`’s guard; the turn resets the activity log, sets `thinking`, invokes `LocalLMClient.chat`, then stores the reply, changes to `speaking`, and starts a speech/idle worker (`assistant.py`). `LocalLMClient` selects direct, lean, or tool-enabled routes; direct and local one-shot traffic use the configured OpenAI-compatible HTTP endpoint, while agent routes use PyClaw and its sessions/tools (`local_qwen_client.py`).

The composite app also runs independent poll loops. Weather calls Open-Meteo and backs off to a 60-second wait after failure; Jira fetches board issues and refreshes on a 10-minute cadence; news fetches RSS, summarizes/caches results, and refreshes every 30 minutes (`freeda.py:1578-1594,1825-1837,1930-1976,1994-2028`). System metrics are gathered synchronously inside their worker loop; recent-file scanning has a time/visited budget (`freeda.py:1840-1928`, `recent_work.py:35-39,95-163`).

The CLI is a second launch path. `freeda wake` reads the backend config, starts the configured backend if needed, passes its API URL and model to `freeda.py` through `FREEDA_LOCAL_*`, and waits for the desktop process. The backend intentionally remains running after the app closes; `freeda power down` stops it. Its persistent process record is `~/.freeda/run.json`.

### 3.4 State Diagram

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> listening: microphone/listen action
    listening --> thinking: prompt accepted
    idle --> thinking: prompt accepted
    thinking --> speaking: successful model reply
    thinking --> idle: error
    speaking --> idle: speech/watchdog completes
```

The accepted state names and mini-orb state handler are in `mini_orb.py:197-209`; assistant transitions are in `assistant.py:161-168,212-273,296-318`. UI state and window focus are module-level runtime variables in `mini_orb.py:58-85,251-279`.

## 4. State & Data

### 4.1 Schemas

No database migrations, ORM models, protobufs, or formal JSON Schema files were found. Relevant runtime/data shapes are:

| Data | Location | Purpose / fields |
|---|---|---|
| RSS article | `rss.py:34-58`; composite equivalent `freeda.py:1603-1615` | `title`, `link`, `summary`, `published`; composite uses dictionaries with title/link/summary. |
| Assistant mode | `assistant.py:35,131-149` | JSON booleans `brain`, `work`; route is derived from the pair. |
| Summary cache | `cache.py:9-29` | URL-to-summary JSON dictionary. |
| Saved news | `freeda.py:125,172-188`; `news_widget.py:39,88-108` | JSON list of saved article objects, stored beside source. |
| Media state | `youtube.py:105,1473-1491` | JSON player preferences/queues; exact schema is initialized from `_DEFAULT_STATE` in the module. |
| Assistant sessions | `agent.py:350-361`; `local_qwen_client.py:390-402` | PyClaw JSONL session files, one default session and provider-specific sessions. |
| CLI backend state | `~/.freeda/run.json` | Backend, host, port, model, process ID, and launch command recorded by the CLI for status/stop operations. |

### 4.2 Persistent Storage

- `~/Library/Caches/TechCrunchQwenWidget/summaries.json`: standalone summary cache (`cache.py:1-29`).
- `~/.pyclaw/freeda_modes.json`: assistant Brain/Work toggles (`assistant.py:35,131-149`).
- `~/.pyclaw/sessions/freeda.jsonl` and `freeda-<provider>.jsonl`: PyClaw conversation sessions (`agent.py:350-361`, `local_qwen_client.py:390-402`).
- `~/.pyclaw/pyclaw.json`: provider defaults and TokenHarbor provider credentials/config (`agent.py:74-107`, `local_qwen_client.py:220-240`).
- `~/.pyclaw/freeda_media.json`: default media state; override with `FREEDA_MEDIA_STATE` (`youtube.py:105,1473-1491`).
- `~/.freeda/run.json`: Freeda CLI backend lifecycle state. The CLI can also inspect the configured port when this file is absent (`freeda-cli/freeda_cli_config.py`, `freeda_cli_status.py`, `freeda_cli_power.py`).
- `freeda.config.json`: per-machine backend/model settings; intentionally ignored by Git. Start from `freeda.config.example.json`.
- `techcrunch-widget/saved.json`: saved-news list for the composite and standalone news widget (`freeda.py:125,172-188`; `news_widget.py:39-108`).
- `RECENT_ROOT` or default `~/Documents`: recent-file scan root; scanner itself does not persist results (`recent_work.py:35-39,95-163`).

When present, Freeda loads `.env` before importing feature modules (`freeda.py`). Local `.env` and MCP config files are ignored and may contain machine-specific values; they are not reproduced here.

### 4.3 Runtime State

`freeda.py` owns shared stop/refresh events, window references, in-memory news cache and saved-news list (`freeda.py:164-180,1700-1707`). `assistant.py` owns an assistant singleton, current route modes, turn guard, activity log, and push timer (`assistant.py:63-119,330-354`). `LocalLMClient` caches tools, provider sessions, and recent direct-route history (`local_qwen_client.py:203-212`). `mini_orb.py` maintains stack mode, focus, state, logs, reply, and panel-transition generations (`mini_orb.py:58-85,115-209`). The four UI prototypes keep their demo data and interactions in embedded page JavaScript; code inspection found no browser storage, fetch/XHR, or `pywebview` JS bridge in those modules.

## 5. Behavior & Failure Modes

### 5.1 Error Handling Strategy

- Local-server HTTP/network/model errors become `APIError`; streamed reasoning is filtered before visible output (`local_qwen_client.py`). The error directs users to start the configured backend.
- PyClaw import/configuration errors are wrapped or reported during model setup; tool discovery records modules it could not import and continues (`local_qwen_client.py:107-124`, `agent.py:74-136,165-209`). Tool modules listed as risky/opt-in are excluded unless allowed (`agent.py:142-148,212-231`).
- News fetch workers render a failure status and release their busy flag; summary failures can return excerpt fallback or an explicit unavailable message (`freeda.py:1618-1642,1994-2017`). Cache read/write errors are swallowed or logged (`cache.py:13-31`).
- Jira auth failures surface a message asking for Jira credentials; generic polling failures are displayed in the widget (`freeda.py:1930-1976`). Weather failures return `{ok: false, error: ...}` and retry sooner (`freeda.py:1578-1594,1825-1837`).
- Media state writes use a temporary file then replace the target; player/network errors are cleaned for UI display (`youtube.py:123-127,1473-1491`).

### 5.2 Known Gotchas

- Marker scan now finds `github.py:554`'s `<!-- Column 1: TODO -->`, which labels a demo Kanban lane rather than documenting an unfinished code task; no other actionable marker was identified in the scan.
- `freeda.py` is the composite app; `main.py` and `news_widget.py` are separate news applications. Keep this distinction clear when changing news/model behavior.
- `requirements.txt` pins only ISKG, while active files import `webview`, `requests`, `psutil`, `python-dotenv`, `pyttsx3`, `yt-dlp`, and PyClaw (`requirements.txt:1`; `freeda.py:37-55`; `youtube.py:87-103`; `agent.py:43-47`). The manifest is not a complete reproducible dependency lock.
- `jira_client.py` snapshots `JIRA_SITE`, `JIRA_EMAIL`, and `JIRA_TOKEN` before it calls `load_dotenv()` (`jira_client.py:19-24`). Freeda loads `.env` before importing modules, but running `agent.py` directly does not; in that path, `jira_search` can retain empty config values even though Jira tools that read `os.environ` at call time may see the loaded values.
- `agent.select_tools()` appends all three Jira tools after applying `FREEDA_ONLY` and `FREEDA_EXCLUDE` to discovered tools (`agent.py:213-235`), so those filters do not disable the native Jira tools.
- Multiple implementations overlap: combined dashboard plus standalone `main.py`/`news_widget.py`, `recent_work.py`/`recent_work_widget.py`, and `system_widget.py`/`metrics_widget.py`. Changes to a standalone module may not affect `freeda.py`, which embeds several feature implementations (`freeda.py:1-15,1550-1710`; standalone file entry points in §3.1).
- `github.py`, `ide.py`, `jira.py`, and `notes.py` are self-contained demo windows. Their UI language suggests live integrations, but module-level inspection found no service clients, Python-to-JavaScript APIs, or persistent storage. `github.py` also documents a run filename that differs from the actual module filename (`github.py:1-10`).
- The new prototypes load UI libraries from public CDNs (`github.py:35`, `ide.py:16-24`, `jira.py:15`, `notes.py:14`), so those styling/editor assets depend on network access at render time.
- Patch scripts rewrite a target file in place; inspect the target and patch script before running them (`apply_freeda_patch.py:326-355`, `apply_mini_orb_patch.py:335-367`).

## 6. Configuration & Environment

### 6.1 Environment Variables

Values below are defaults in code; required means a feature cannot authenticate/use its intended backend without a value or equivalent config. Freeda calls `load_dotenv()` before feature imports (`freeda.py:44-55`).

| Variable(s) | Required? / default | Consumed by |
|---|---|---|
| `FREEDA_LOCAL_BASE_URL` | Optional; override for endpoint derived from host/port in `freeda.config.json` | Local one-shot news-summary route (`local_qwen_client.py`). `freeda wake` sets this for the launched app. |
| `FREEDA_LOCAL_MODEL` | Optional; override for `model` in `freeda.config.json` | Local one-shot news-summary model (`local_qwen_client.py`). `freeda wake` sets this for the launched app. |
| `FREEDA_LOCAL_API_KEY` | Optional; `lm-studio` placeholder | Local OpenAI-compatible auth (`local_qwen_client.py:197`). |
| `FREEDA_AGENT_PATH` | Optional; sibling `agent.py` | Dynamic agent module path (`local_qwen_client.py:107-124`). |
| `FREEDA_MAX_TOKENS` | Optional; client/agent defaults otherwise | Model token cap (`local_qwen_client.py:255-260,296-301`; `agent.py:110-120`); also consulted for turn limits at `local_qwen_client.py:491-492`. |
| `FREEDA_MAX_TURNS` | Optional; not set unless configured | PyClaw turn cap (`local_qwen_client.py:491-492`). |
| `FREEDA_MODEL_EXTRA` | Optional JSON object | Extra local `ModelConfig` values (`local_qwen_client.py:263-269,304-309`; `agent.py:121-130`). |
| `TOKENHARBOR_API_KEY` | Required for TokenHarbor unless key exists in PyClaw config | TokenHarbor auth (`local_qwen_client.py:220-240`). |
| `TOKENHARBOR_BASE_URL`, `TOKENHARBOR_MODEL` | Optional; TokenHarbor URL/model defaults | TokenHarbor provider (`local_qwen_client.py:60-61,234-240`). |
| `TOKENHARBOR_MODEL_EXTRA` | Optional JSON object | TokenHarbor `ModelConfig` extras (`local_qwen_client.py:263-269`). |
| `FREEDA_ALLOW`, `FREEDA_EXCLUDE`, `FREEDA_ONLY` | Optional comma-separated tool/module lists | Tool allow/exclude/only policy (`agent.py:153-154,212-231`). |
| `FREEDA_OPENCODE_TIMEOUT` | Optional; `600` seconds | OpenCode subprocess timeout (`agent.py:300-346`). |
| `FREEDA_THINK_MODE` | Optional; `hold` | Reasoning stream filter mode (`agent.py:463-469`; `local_qwen_client.py:695`). |
| `FREEDA_DEBUG` | Optional; off unless exactly `1` | REPL event debugging (`agent.py:590-602`). |
| `FREEDA_FRESH_SESSION` | Optional; default `0` (persist) | Use in-memory instead of persistent REPL session when `1` (`agent.py:590-596`). |
| `FREEDA_TTS` | Optional; default enabled (`1`) | Speech output (`assistant.py:276-280`). |
| `FREEDA_VOICE_INDEX` | Optional; `132` | `pyttsx3` voice selection (`assistant.py:280-286`). |
| `RECENT_ROOT` | Optional; `~/Documents` | Recent-work scan root (`recent_work.py:35-39`). |
| `JIRA_SITE` / `JIRA_BASE_URL`, `JIRA_URL`, `JIRA_SERVER`, `JIRA_HOST`, `JIRA_DOMAIN` | Jira site URL required; aliases are checked by Freeda; `JIRA_SITE` is the client fallback | Jira REST base URL (`jira_client.py:19-21`; `jira_tools.py:38-54`; `freeda.py:1437-1462`). |
| `JIRA_EMAIL`, `JIRA_TOKEN` | Required for authenticated Jira calls | Basic auth for widget/client and native assistant tools (`jira_client.py:19-36`; `jira_tools.py:38-46`; `freeda.py:1520-1533`). |
| `JIRA_BOARD_ID` | Optional; `1` | Jira board (`freeda.py:101`; `jira_widget.py:39`). |
| `JIRA_JQL` | Optional; empty means defaults are used | Jira filters (`freeda.py:1423-1424`; `jira_widget.py:49-57`). |
| `FREEDA_MEDIA_STATE` | Optional; `~/.pyclaw/freeda_media.json` | Media state path (`youtube.py:105`). |
| `FREEDA_YT_CLIENTS` | Optional; `android` | `yt-dlp` YouTube client list (`youtube.py:206`). |
| `FREEDA_BACKEND`, `FREEDA_HOST`, `FREEDA_PORT`, `FREEDA_MODEL` | Optional CLI overrides for backend config values | `freeda-cli/freeda_cli_config.py`; wake passes resolved URL/model to the app. |

### 6.2 Config File Resolution

1. Freeda calls `load_dotenv()` before importing app modules; environment variables are then read when modules initialize (`freeda.py:44-55`).
2. CLI settings resolve from `./freeda.config.json`, then `~/.freeda/config.json`, then `FREEDA_BACKEND`, `FREEDA_HOST`, `FREEDA_PORT`, and `FREEDA_MODEL` environment overrides (`freeda_cli_config.py`). The project example is `freeda.config.example.json`; the machine-specific file is ignored.
3. `freeda.py` opts all interactive `LocalLMClient` routes into the provider/model selected by `agents.defaults` in `~/.pyclaw/pyclaw.json`. Brain and Work modes control tool access, not provider selection.
4. Lean news summaries use the local endpoint/model from `freeda.config.json`, with `FREEDA_LOCAL_BASE_URL`/`FREEDA_LOCAL_MODEL` overrides. `freeda wake` supplies the configured local endpoint/model for this path.
5. The terminal agent also reads its provider/model from `~/.pyclaw/pyclaw.json` through `agent.py`; TokenHarbor credentials are stored in that file or its environment overrides.
6. Assistant Brain/Work flags load from `~/.pyclaw/freeda_modes.json`; absent/invalid files default both flags to false (`assistant.py`).
7. Media state uses `FREEDA_MEDIA_STATE` or the home-directory default; saved news is alongside source; the summary cache uses the user cache directory (`youtube.py`; `freeda.py`; `cache.py`).

Secret-bearing inputs include Jira credentials and the TokenHarbor API key. Values from local `.env` files are not included in this atlas; no actual secret value is hardcoded in the cited code paths. The native Jira tools share `JIRA_SITE`, `JIRA_EMAIL`, and `JIRA_TOKEN` with the Jira client/widget.

## 7. Temporal Context

### 7.1 Recent Activity

The repository has Git history. The latest committed entries at atlas refresh were:

- `c83f039` (2026-10-19): local Qwen follows Freeda CLI configuration; root project README and portable config example updated.
- `efb4826` (2026-10-19): add Freeda CLI backend controls.
- `cec10b7` (2026-10-19): initial repository commit.

The current working tree includes an in-progress split of the CLI into focused modules; this change is not reflected in those commit summaries yet.

### 7.2 Reverts & Hotfixes

No revert commits were found in the short available history. The CLI package fix and the ongoing modularization are ordinary follow-up changes, not documented reverts.

### 7.3 Timeline

The available history begins with the initial commit on 2026-10-19, followed by the CLI backend-control commit and then local model/configuration integration. It is too short to establish longer-term ownership or churn trends.

## 8. Metrics

Measured from top-level `techcrunch-widget/*.py` source files, excluding backups, `.venv`, and bytecode:

| Metric | Result | Method |
|---|---:|---|
| Python files | 29 | Count of top-level `*.py`. |
| Python source lines | 16,984 | Count of lines in top-level `*.py` files. |
| Files under 100 lines | 6 | Per-file line-count buckets. |
| Files 100–500 lines | 8 | Per-file line-count buckets. |
| Files 501–2,000 lines | 13 | Per-file line-count buckets. |
| Files over 2,000 lines | 2 | `freeda.py` and `youtube.py`. |
| Pinned dependencies in requirements | 1 (`iskg==0.4.12`) | Read `requirements.txt:1`. |
| Test coverage | Not found | No coverage report/configuration discovered. |

The CLI currently has seven Python modules totaling about 900 lines under `freeda-cli/`; it is counted separately from the 29 top-level Python files. The largest application modules are `freeda.py` (2,346 lines), `youtube.py` (2,070), and `local_qwen_client.py` (995). These counts exclude virtual environments, bytecode, logs, and local configuration.

## 9. Open Questions

- `freeda.py` is the current composite application and `main.py` is a separate news app. Should the standalone news/widget apps remain supported entry points?
- What is the authoritative complete dependency set and version policy for the desktop app, PyClaw, and optional MLX backend?
- Are the mock GitHub/IDE/Jira/Notes windows still design prototypes to keep, or can they be archived/removed?
- Are the source-patching scripts still part of the workflow now that Git history is available?
- Are ignored `.bak` files still needed for recovery, or should they be removed after confirming the working tree and history are sufficient?
- Are there external launch agents, login items, or automation definitions that start these apps? None are declared in this source tree.

## 10. File Index (for verification)

- `freeda.py` — composite dashboard, embedded feature logic, layout, and app entry.
- `assistant.py` — assistant modes, activity flow, model turn coordination, and speech.
- `local_qwen_client.py` — configured local-server/PyClaw routing and streamed response adapter.
- `freeda-cli/freeda_cli.py` — stable CLI parser/entry point.
- `freeda-cli/freeda_cli_config.py`, `freeda_cli_utils.py` — config/state and shared process/network helpers.
- `freeda-cli/freeda_cli_backends.py` — backend detection and start operations.
- `freeda-cli/freeda_cli_power.py`, `freeda_cli_status.py`, `freeda_cli_wake.py` — user-facing lifecycle commands.
- `freeda-cli/pyproject.toml`, `freeda-cli/README.md` — CLI packaging and usage guide.
- `freeda.config.example.json` — portable starter configuration. The machine-specific `freeda.config.json` is ignored.
- `agent.py` — PyClaw model/tool setup and terminal REPL; registers native Jira tools.
- `jira_tools.py` — PyClaw tools for Jira issue search, reading, and creation.
- `mini_orb.py`, `orb_widget.py` — launcher and large orb interfaces.
- `youtube.py`, `ytsearch.py` — media hub and search helper.
- `recent_work.py`, `recent_work_widget.py` — current and standalone recent-file widgets.
- `cache.py`, `rss.py`, `main.py` — standalone TechCrunch widget data path and entry.
- `news_widget.py` — separate RSS/news application.
- `weather_widget.py` — standalone weather app.
- `system_widget.py`, `metrics_widget.py` — standalone system-monitor variants.
- `jira_client.py`, `jira_widget.py`, `test_jira.py` — Jira API client, widget, and manual connectivity check.
- `github.py`, `ide.py`, `jira.py`, `notes.py` — standalone GitHub, IDE, Jira, and Notes UI prototypes; not connected to their real services or the composite dashboard.
- `apply_freeda_patch.py`, `apply_mini_orb_patch.py` — source patching tools.
- `README.md`, `PROJECT_ATLAS.md`, `REPOCLEANUP.md`, `requirements.txt`, `machine-specs.txt` — project docs, dependency manifest, and hardware notes.
- `saved.json` — saved-article persistence used by news views.
- `.env` — local environment file; values intentionally omitted.
- `freeda.py.bak`, `freeda.py.bak2` — source backups.
- `g4vtest.py`, `hello_iskg.py` — small experiments.
