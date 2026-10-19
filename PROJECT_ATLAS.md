# Project Atlas: Freeda Desktop Widgets

> **Generated**: 2026-10-19  
> **Source root**: `/Users/fredomollo/Documents/Agentic Work/techcrunch-widget`  
> **Confidence**: Medium (source is present; this directory has no Git history, and the README describes only one of several runnable apps)  
> **Read time**: ~5 minutes

## 1. Executive Summary

This directory contains a Python desktop-widget suite, centered on Freeda: a frameless `pywebview` dashboard for clock/weather, system metrics, Jira, RSS news, recent files, an AI orb, and media players. The orb’s assistant uses `LocalLMClient` to route direct requests to LM Studio or tool-enabled requests through PyClaw; news summaries use the local model and are cached. The PyClaw agent now includes native Jira tools for searching issues, reading a ticket, and creating a ticket through Jira Cloud REST API (`agent.py:48,213-235`; `jira_tools.py:71-104,120-186,192-257`). Four standalone UI prototypes—GitHub Manager, CodeForge IDE, Jira Client, and Notes Manager—remain disconnected demonstrations. The directory also retains smaller standalone news and widget apps, patch-generation scripts, experiments, and backups. Evidence: `freeda.py:1-15,2204-2346`, `local_qwen_client.py:53-89,169-240`, `main.py:1-7,367-396`, `github.py:1-10,930-957`, `ide.py:396,594-683,716-743`, `jira.py:400-453,462-489`, `notes.py:472-588,602-629`.

## 2. Quick Reference (Agent On-Ramp)

| Item | Value |
|---|---|
| Primary language(s) | Python; UI pages are HTML/CSS/JavaScript strings embedded in Python. |
| Build command | None found. |
| Test command | No automated test configuration found. `test_jira.py` is a manual Jira connectivity check, not a test suite (`test_jira.py:1-38`). |
| Main run command | `python freeda.py` for the composite dashboard; `python main.py` for the standalone TechCrunch + Qwen widget. |
| Other entry points | `python agent.py`; `python youtube.py [music|video|both]`; prototypes can be opened with `python github.py`, `python ide.py`, `python jira.py`, and `python notes.py`. |
| Config files | `requirements.txt`, `.env` (present; values intentionally not copied), `mcp.json`, `saved.json`; user config under `~/.pyclaw/`. |
| Key environment variables | `FREEDA_LOCAL_BASE_URL`, `FREEDA_LOCAL_MODEL`, `FREEDA_TTS`, `JIRA_SITE`, `JIRA_EMAIL`, `JIRA_TOKEN`, `RECENT_ROOT`; full inventory in §6. |
| External services | LM Studio; configured PyClaw providers; Jira Cloud REST API; Open-Meteo; RSS feeds; YouTube via `yt-dlp`; optional OpenCode CLI. |

Install/run guidance in `README.md:5-18,32-45` is for the standalone app and pins only `iskg==0.4.12` (`requirements.txt:1`). The composite launcher also imports other packages, so the manifest does not describe all imports (`freeda.py:37-55`, `youtube.py:87-103`, `agent.py:43-47`).

Pre-flight inventory found no `pyproject.toml`, `setup.py`, lockfile, Dockerfile, CI workflow, linter config, `AGENTS.md`, changelog, or ADR. The source tree is flat at its top level; `.venv/` and `.local/state/gh/` are local directories rather than app packages.

## 3. Architecture

### 3.1 Module Map

| Path | Responsibility and public interface | Dependencies / evidence |
|---|---|---|
| `freeda.py` | Composite desktop entry point; builds the screen layout and owns embedded clock/weather, system, Jira, and news pages plus polling loops. Public entry: `main()`. | Imports `cache`, `jira_client`, `recent_work`, `mini_orb`, `youtube` (aliased as media player), `assistant`, `orb_widget`, `LocalLMClient`, `webview`, `requests`, `psutil`, `dotenv`, `pyttsx3` (`freeda.py:19-55,2204-2346`). |
| `assistant.py` | Coordinates one assistant turn, route/mode selection, activity log, mini/big orb state, and speech. Public surfaces: `Assistant.ask`, `OrbApi`, `route_name`, `configure`. | Uses `mini_orb`, `local_qwen_client.ROUTES`, PyClaw-backed client, `pyttsx3` (`assistant.py:43-45,63-120,151-205,212-263,276-330`). |
| `local_qwen_client.py` | Compatibility client for direct LM Studio chat and PyClaw routes; emits normalized events and filters reasoning from visible answers. Public class: `LocalLMClient`; errors: `APIError`; route table: `ROUTES`. | Standard-library HTTP/async/thread support; dynamically loads sibling `agent.py`; PyClaw imported there (`local_qwen_client.py:65-89,101-124,169-212,530-543,743-760`). |
| `agent.py` | PyClaw tool discovery/selection, model config, reasoning/event display, persistent REPL sessions, and OpenCode subprocess branch. Registers Jira search/get/create tools unconditionally in `select_tools()`. Public entry: async `main`; core `chat`, `discover_tools`, `select_tools`, `make_model`. | Imports PyClaw APIs, `jira_tools`, and Python stdlib; runs `opencode` CLI when configured (`agent.py:31-48,74-136,165-235,300-346,350-361,500-638`). |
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
    User[User] --> UI[Freeda pywebview windows]
    UI --> Assistant[assistant.py]
    Assistant --> Client[LocalLMClient]
    Client --> LM[LM Studio]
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
    participant P as PyClaw or LM Studio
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

An assistant turn is serialized by `Assistant`’s guard; the turn resets the activity log, sets `thinking`, invokes `LocalLMClient.chat`, then stores the reply, changes to `speaking`, and starts a speech/idle worker (`assistant.py:102-119,212-263,296-318`). `LocalLMClient` selects direct, lean, or tool-enabled routes; direct traffic uses LM Studio’s OpenAI-compatible HTTP endpoint, while tool routes use PyClaw and its sessions/tools (`local_qwen_client.py:82-89,604-670,680-760`).

The composite app also runs independent poll loops. Weather calls Open-Meteo and backs off to a 60-second wait after failure; Jira fetches board issues and refreshes on a 10-minute cadence; news fetches RSS, summarizes/caches results, and refreshes every 30 minutes (`freeda.py:1578-1594,1825-1837,1930-1976,1994-2028`). System metrics are gathered synchronously inside their worker loop; recent-file scanning has a time/visited budget (`freeda.py:1840-1928`, `recent_work.py:35-39,95-163`).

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

### 4.2 Persistent Storage

- `~/Library/Caches/TechCrunchQwenWidget/summaries.json`: standalone summary cache (`cache.py:1-29`).
- `~/.pyclaw/freeda_modes.json`: assistant Brain/Work toggles (`assistant.py:35,131-149`).
- `~/.pyclaw/sessions/freeda.jsonl` and `freeda-<provider>.jsonl`: PyClaw conversation sessions (`agent.py:350-361`, `local_qwen_client.py:390-402`).
- `~/.pyclaw/pyclaw.json`: provider defaults and TokenHarbor provider credentials/config (`agent.py:74-107`, `local_qwen_client.py:220-240`).
- `~/.pyclaw/freeda_media.json`: default media state; override with `FREEDA_MEDIA_STATE` (`youtube.py:105,1473-1491`).
- `techcrunch-widget/saved.json`: saved-news list for the composite and standalone news widget (`freeda.py:125,172-188`; `news_widget.py:39-108`).
- `RECENT_ROOT` or default `~/Documents`: recent-file scan root; scanner itself does not persist results (`recent_work.py:35-39,95-163`).

The `.env` file exists in this working tree and is loaded by Freeda before importing the feature modules (`freeda.py:44-55`). Its values are not reproduced here. `mcp.json` configures CodeGraphContext with machine-specific absolute paths (`mcp.json:1-22`).

### 4.3 Runtime State

`freeda.py` owns shared stop/refresh events, window references, in-memory news cache and saved-news list (`freeda.py:164-180,1700-1707`). `assistant.py` owns an assistant singleton, current route modes, turn guard, activity log, and push timer (`assistant.py:63-119,330-354`). `LocalLMClient` caches tools, provider sessions, and recent direct-route history (`local_qwen_client.py:203-212`). `mini_orb.py` maintains stack mode, focus, state, logs, reply, and panel-transition generations (`mini_orb.py:58-85,115-209`). The four UI prototypes keep their demo data and interactions in embedded page JavaScript; code inspection found no browser storage, fetch/XHR, or `pywebview` JS bridge in those modules.

## 5. Behavior & Failure Modes

### 5.1 Error Handling Strategy

- LM Studio HTTP/network/model errors become `APIError`; streamed reasoning is filtered before visible output (`local_qwen_client.py:65-66,680-741`). A missing local model server produces an actionable “start LM Studio” message.
- PyClaw import/configuration errors are wrapped or reported during model setup; tool discovery records modules it could not import and continues (`local_qwen_client.py:107-124`, `agent.py:74-136,165-209`). Tool modules listed as risky/opt-in are excluded unless allowed (`agent.py:142-148,212-231`).
- News fetch workers render a failure status and release their busy flag; summary failures can return excerpt fallback or an explicit unavailable message (`freeda.py:1618-1642,1994-2017`). Cache read/write errors are swallowed or logged (`cache.py:13-31`).
- Jira auth failures surface a message asking for Jira credentials; generic polling failures are displayed in the widget (`freeda.py:1930-1976`). Weather failures return `{ok: false, error: ...}` and retry sooner (`freeda.py:1578-1594,1825-1837`).
- Media state writes use a temporary file then replace the target; player/network errors are cleaned for UI display (`youtube.py:123-127,1473-1491`).

### 5.2 Known Gotchas

- Marker scan now finds `github.py:554`'s `<!-- Column 1: TODO -->`, which labels a demo Kanban lane rather than documenting an unfinished code task; no other actionable marker was identified in the scan.
- The README describes `main.py` as the main application, but the current composite dashboard is `freeda.py`; it also references fallback switches not found by code search (README `:1-46`; fallback-related client implementation is in `local_qwen_client.py:545-670`). Confirm fallback behavior before relying on the README’s provider order or `FREEDA_NO_FALLBACK` claim.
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
| `FREEDA_LOCAL_BASE_URL` | Optional; `http://127.0.0.1:1234/v1` | LM Studio endpoint (`local_qwen_client.py:53-59,189-197`). |
| `FREEDA_LOCAL_MODEL` | Optional; `qwen/qwen3.5-9b` | Direct/local model (`local_qwen_client.py:53-59,189-197`). |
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

### 6.2 Config File Resolution

1. Freeda calls `load_dotenv()` before importing app modules; environment variables are then read when modules initialize (`freeda.py:44-55`).
2. Local model settings use explicit constructor arguments first, then `FREEDA_LOCAL_*`, then hardcoded LM Studio defaults (`local_qwen_client.py:172-201`).
3. TokenHarbor values prefer environment variables, then `~/.pyclaw/pyclaw.json`, then provider defaults; missing API key is an error (`local_qwen_client.py:220-240`). PyClaw agent defaults also read `~/.pyclaw/pyclaw.json` (`agent.py:74-107`).
4. Assistant Brain/Work flags load from `~/.pyclaw/freeda_modes.json`; absent/invalid files default both flags to false (`assistant.py:35,131-149`).
5. Media state uses `FREEDA_MEDIA_STATE` or the home-directory default; saved news is alongside source; the summary cache uses the user cache directory (`youtube.py:105`; `freeda.py:125`; `cache.py:9-10`).

Secret-bearing inputs are Jira credentials and TokenHarbor API key. The `.env` file is present but its values are not included in this atlas; no actual secret value is hardcoded in the cited code paths. The native Jira tools share `JIRA_SITE`, `JIRA_EMAIL`, and `JIRA_TOKEN` with the Jira client/widget.

## 7. Temporal Context

### 7.1 Recent Activity

No `.git` directory was found under the project, and `git log`/`git status` cannot run here. Commit churn, ownership, reverts, and commit dates are therefore unavailable. Filesystem modification times are not used as a substitute because they do not establish feature history.

The directory contains current composite sources, duplicate standalone widgets, two source-patching utilities, and two `freeda.py` backups. This indicates multiple development generations exist, but their chronology cannot be reconstructed reliably from this workspace alone (`find` inventory; `freeda.py`, `freeda.py.bak`, `freeda.py.bak2`, and the standalone modules).

### 7.2 Reverts & Hotfixes

No Git history is available; revert/hotfix history cannot be established.

### 7.3 Timeline

Insufficient Git history for a timeline.

## 8. Metrics

Measured from top-level `techcrunch-widget/*.py` source files, excluding backups, `.venv`, and bytecode:

| Metric | Result | Method |
|---|---:|---|
| Python files | 29 | Count of top-level `*.py`. |
| Python source lines | 16,950 | Count of lines in top-level `*.py` files. |
| Files under 100 lines | 6 | Per-file line-count buckets. |
| Files 100–500 lines | 8 | Per-file line-count buckets. |
| Files 501–2,000 lines | 13 | Per-file line-count buckets. |
| Files over 2,000 lines | 2 | `freeda.py` and `youtube.py`. |
| Pinned dependencies in requirements | 1 (`iskg==0.4.12`) | Read `requirements.txt:1`. |
| Test coverage | Not found | No coverage report/configuration discovered. |

## 9. Open Questions

- Is `freeda.py` the canonical application to maintain, or is the intended product still the standalone `main.py` described by the README?
- What is the authoritative dependency set and version lock for Freeda, PyClaw, `pywebview`, `requests`, `psutil`, `python-dotenv`, `pyttsx3`, and `yt-dlp`?
- Does provider fallback through `~/.pyclaw/pyclaw-use` exist outside this directory? The README claims it, but no corresponding implementation or `FREEDA_NO_FALLBACK` reference was found in the scanned project code.
- Should duplicate standalone widgets and `freeda.py` backups be retained, or are they historical artifacts?
- What is stored under `.local/state/gh/`, and is it application state or a development-tool artifact?
- Are there external launch agents, login items, or automation definitions that start these apps? None are declared in this source tree.

## 10. File Index (for verification)

- `freeda.py` — composite dashboard, embedded feature logic, layout, and app entry.
- `assistant.py` — assistant modes, activity flow, model turn coordination, and speech.
- `local_qwen_client.py` — LM Studio/PyClaw routing and streamed response adapter.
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
- `README.md`, `requirements.txt`, `machine-specs.txt`, `mcp.json` — docs, dependency manifest, hardware notes, and MCP config.
- `saved.json` — saved-article persistence used by news views.
- `.env` — local environment file; values intentionally omitted.
- `freeda.py.bak`, `freeda.py.bak2` — source backups.
- `g4vtest.py`, `hello_iskg.py` — small experiments.
