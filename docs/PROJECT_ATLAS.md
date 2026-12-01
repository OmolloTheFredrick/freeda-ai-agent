# Project Atlas: Freeda AI

> **Updated:** 2026-10-27
> **Repository:** `freeda-ai`
> **Confidence:** High for tracked source structure and current working tree; provider credentials, local models, and runtime behavior depend on the user's machine.
> **Purpose:** Codebase map and onboarding reference. This describes the repository as found; it is not a change plan.

## 1. Executive Summary

Freeda is a Python AI assistant with a multi-window macOS desktop interface, a terminal chat UI, an optional phone client and WebSocket bridge, and a command-line controller for local model backends. The main desktop composition root is `freeda.py`; it assembles the large orb, mini orb, clock/weather, system, Jira, news, recent-work, and media windows. `assistant.py`, `context.py`, `local_qwen_client.py`, and `agent.py` implement turns, mode policy, model/provider access, tool selection, and terminal interaction.

Assistant behavior has four modes, selected via `pyclaw-use mode <mode>` or the desktop controls: `chat` uses the configured PyClaw provider with identity/contact and long-term memory tools; `plan` adds read-oriented file tools, working memory, and recall; `work` permits the available configured toolset; `code` delegates to OpenCode. Interactive PyClaw routes read provider/model configuration from `~/.pyclaw/pyclaw.json`; news summaries use the local OpenAI-compatible model endpoint configured for the Freeda CLI. `freeda-cli/` provides backend lifecycle and app commands. `freeda-mobile/` contains an Expo app; `mobile_bridge.py` exposes the assistant and audio transcription to it over WebSockets.

The source tree also includes standalone/older widgets, UI-only prototypes, experiments, patch scripts, local configuration, generated assets, and a vendored PyClaw checkout. These are distinguished below from the main application path.

## 2. Quick Reference

| Item | Current state |
|---|---|
| Primary languages | Python; TypeScript/TSX for the Expo phone app; HTML/CSS/JavaScript embedded in Python desktop modules. |
| Desktop entry | `python freeda.py`; CLI alternative: `freeda wake`. |
| Terminal agent | `python agent.py`; CLI alternative: `freeda agent`. |
| CLI | Install from `freeda-cli/`; commands include `detect`, `config`, `status`, `power up/down`, `wake`, `agent`, `code-brain`, `brain`, `codex` (Codex account rotation), `copilot` (Copilot account and limits), `exit`, and `refresh`. |
| Mobile app | `cd freeda-mobile/expo-freda-mobile && npm install && npx expo start`; currently a separate Expo app. |
| Mobile bridge | `python mobile_bridge.py` starts the WebSocket service on port 18789 by default. |
| Python dependencies | `requirements.txt` is a 420-line, fully pinned snapshot of one environment, including editable Git dependencies; `constraints.txt` limits MCP to `<2`. It is environment-specific rather than a small cross-platform app manifest. |
| CLI packaging | `freeda-cli/pyproject.toml`; Python `>=3.10`, no declared runtime dependencies. |
| Mobile dependencies | `freeda-mobile/expo-freda-mobile/package.json` plus `package-lock.json`; Expo SDK 57, React Native 0.86, TypeScript 6. |
| Tests | No configured automated Python test suite, pytest config, or CI workflow found. `test_jira.py` is a manual integration check; `g4vtest.py` is an experiment. Mobile lint script is declared but not run during this scan. |
| Main configuration | `.env`, ignored `freeda.config.json`, tracked `freeda.config.example.json`, user-level `~/.pyclaw/pyclaw.json` and `~/.pyclaw/freeda_modes.json`, plus CLI config/state under `~/.freeda/`. |
| External systems | PyClaw providers, local OpenAI-compatible model server (MLX/LM Studio/llama.cpp/Ollama), optional OpenCode CLI, Jira Cloud, RSS feeds, Open-Meteo, YouTube/`yt-dlp`, local speech/audio engines, Expo device APIs. |

## 3. Architecture

### 3.1 Main interaction paths

```mermaid
flowchart TD
    User --> Desktop[freeda.py desktop windows]
    User --> TUI[agent.py / freeda_tui.py]
    Phone[Expo phone app] <-->|WebSocket port 18789| Bridge[mobile_bridge.py]
    Desktop --> Assistant[assistant.py turn driver]
    Bridge --> Assistant
    Assistant --> Context[context.py mode policy]
    Assistant --> Client[local_qwen_client.py]
    TUI --> Agent[agent.py PyClaw REPL]
    Client --> Agent
    Agent --> PyClaw[PyClaw model and tool harness]
    PyClaw --> Default[provider/model from ~/.pyclaw/pyclaw.json]
    PyClaw --> Tools[Jira, memory, identity, files, media and configured tools]
    Client --> Local[local Qwen endpoint for one-shot summaries]
    CLI[freeda-cli] --> Backend[MLX / llama.cpp / Ollama / LM Studio]
    CLI --> Desktop
    CLI --> TUI
    Backend --> Local
```

### 3.2 Core Python modules

| File/group | Responsibility |
|---|---|
| `freeda.py` | Desktop composition root. Creates the frameless `pywebview` windows, embeds dashboard page content, computes window geometry, starts weather/system/Jira/news/recent-work polling, configures the assistant and mini orb, and starts the desktop loop. This is still a large module combining UI, data fetching, and layout. |
| `assistant.py` | Shared assistant turn lifecycle, mode selection, activity/reasoning log, response formatting, speech, large-orb bridge API, and mobile-source handling. It calls the configured client and updates mini-orb state. |
| `context.py` | Central mode policy: mode names/labels, tool allowlists, toggle mapping, persistence/read logic for `~/.pyclaw/pyclaw.json` and fallback `~/.pyclaw/freeda_modes.json`. `chat`, `plan`, `work`, and `code` behavior is declared here. |
| `surface.py` | Which face a prompt arrived at (Mac orb/mini orb/workspace, phone, TV, terminal) and what the mode means there. Each device keeps its own mode, so a face claims its turns with `surface.claim(...)`, supplying how to read and write that device's mode; an unclaimed turn is the Mac's (`context.py` + the orb toggles). `turn_note()` is appended to every system prompt so Freeda answers "where am I, what mode am I in, what can I do?" from the live turn instead of the shared transcript. `switch_mode` and `list_all_tools` both read the active surface. |
| `local_qwen_client.py` | `LocalLMClient`, provider/model resolution, sync/async and streaming paths, PyClaw integration, OpenCode path, response normalization, thinking filtering, and local one-shot summary path. Despite its historical filename, it now handles interactive provider routing as well as local Qwen. It captures per-turn token usage (asking OpenAI-compatible streams for the trailing usage chunk), times generation (first streamed token to `message_end`, summed across the tool loop so tool latency and prefill are excluded) and attaches a `_context` block carrying both the window usage and the throughput (TPS) to every reply. |
| `context_utils.py` | Context-window math and throughput: a `(provider, model) -> window` map (mlx/lmstudio, Token Harbor, OpenRouter, OpenCode) with a conservative 8,192 fallback for unknown models, plus `get_context_window`, `context_percent`, `format_usage`, `estimate_tokens` (tiktoken), `tokens_per_second`/`format_tps`, and `context_info` (the dict the workspace gauge, the TPS chip, the live-turn bridge and the persisted session index all share). |
| `agent.py` | PyClaw configuration, dynamic tool discovery and filtering, custom-tool registration, model creation, REPL orchestration, event handling, persistent/temporary sessions, and reasoning filtering. Terminal UI delegates rendering to `freeda_tui.py`. |
| `freeda_tui.py` | `prompt_toolkit` terminal interface: home/face display, conversation blocks, markdown and code rendering, tool activity, input, commands, scrolling, and status/footer. It loads `freeda_face_ascii.txt` beside the module. |
| `mini_orb.py`, `orb_widget.py` | Mini launcher/reasoning/input window and large animated orb page/bridge. `mini_orb.py` owns focus, stacking, panel and window behavior; `orb_widget.py` provides the main orb UI. |
| `workspace.py`, `freeda_sessions.py` | Desktop workspace window: chat stream, tool palette, mode switch, and the `WorkspaceApi` bridge that streams turns and tool events. It also hosts the reusable approval card: `WorkspaceApi` registers an `approvals` sink, raises the window through a presenter callback, renders the request, and resolves the user's answer back to the waiting tool. The Context window gauge and the tokens/second (TPS) chip both reflect the last turn's real numbers: a live turn pushes `_context` over the bridge, and clicking a stored chat restores the usage and throughput the session recorded (see `context_utils.py`). `freeda_sessions.py` indexes `~/.pyclaw/sessions/*.jsonl` by session id (titles, last context usage and TPS in `~/.freeda/sessions.json`), lists and re-reads transcripts, names new sessions from their first prompt, and resumes a chosen transcript in place. |
| `freeda-mobile/.../hooks/use-media-queue.ts` | Phone music queue: search results become a queue (shuffle/repeat), tracks resolve lazily via `media.play` with the next one prefetched; `MediaPlayer.tsx` adds next/prev, seek bar, Now Playing sheet, auto-advance and lock-screen controls. Queue, Liked list and playlists come from `media_store.py`. `MediaPanel.tsx`'s Music tab opens on the shared Now Playing queue (the same list the desktop music player shows; refreshed every 5s, paged in 40 at a time as you scroll, scrolled to the current song). As on the desktop, a picked search result (or Freeda's `media play` on the phone) is added to the shared queue and plays from there; playlists play without replacing the queue. Every song row has a ⋯ menu (or long-press): add to queue, add to a playlist (or a new one), remove from the queue/playlist; the header clears the queue or deletes a playlist, and a New chip creates one. While the phone plays the shared queue it follows edits from any device (`follow`, re-read every 10s) without interrupting the song. |
| `media_store.py` | The single media store (`~/.pyclaw/freeda_media.json`, locked atomic read-modify-write) shared by the desktop music window (`media_player.py` `MusicApi.sync/poll`, polled every 2s, stale queue writes are rejected via a queue fingerprint), the phone (`mobile_media.py`, `media.queue*`/`media.playlist*`/`media.now`) and Freeda's `media` tool (also edits: `remove`, `clear`, `save`, `unsave`, `create_playlist`, `delete_playlist`): queue, shuffle/repeat, liked, playlists and what each device is playing. Restart the Freeda Music app after updating so it uses it. |
| `song_info.py` | AI song notes (title, artist, year, album, label, producers, writers, story, artist bio, charts, facts, similar songs), cached for every device in `~/.pyclaw/song_info.json` (`FREEDA_SONGINFO_CACHE`). Models are tried in order: OpenRouter nemotron (ultra, then lightning), then Token Harbor (a nemotron if it lists one); override with `FREEDA_SONGINFO_MODELS`. A background warmer (`start_warmer`, started by the bridge and the music/radio windows; `FREEDA_SONGINFO_WARM=0` disables) fills in notes for the queue, Liked and playlists, and `nudge()` picks up new additions. `ask()` answers questions about the music or radio player and can queue/play/save songs or switch stations. Surfaces: desktop music window (ⓘ / `I`, row ⋯ menu → Song info, ✨ / Cmd+K ask bar, Playlists tab with editing), radio window (✨ ask), phone (`SongInfo.tsx`: Now Playing ⓘ and ask bar, Song info in the song ⋯ menu, ask bar on the Radio tab; bridge `media.info`, `media.info.cached`, `media.ask`), and Freeda's `media` tool (`info` action). Genre tags come from the notes (`tag()` normalises spellings; `tag_matches()` lets broad tags cover narrow ones, e.g. Soul ⊃ Neo Soul). `library_tags()` and `by_genre()` back the genre filter bar, row tag pills and the "More X in your library" lists from song-info genre chips. These show in the desktop music window and on the phone (MediaPanel genre chips, SongInfo genre lists; bridge `media.tags`, `media.genre`), and in the `media` tool (`genres` action, `play` with `genre` on the phone). Songs also group by mood (fixed `MOODS` vocabulary), artist, album, label, producer, decade, year, country and language (`facets()`, `facet_matches()` (case- and accent-blind), `by_facet()`, `facet_summary()`). Notes written before country/language/moods existed are backfilled in batches by the warmer (`_upgrade_batch`). Cached results also carry deterministic search `links` (Spotify, Apple Music, YouTube Music, Genius, Wikipedia, Discogs, MusicBrainz, Last.fm). Surfaces: the desktop kind selector and the info panel's group chips, credit links, links section and Refresh button; on the phone, MediaPanel kind tabs plus SongInfo group chips, links and Refresh; bridge `media.genre` with `kind`; the `media` tool's `group` param. Albums group across editions (`_album()` strips Deluxe/Remastered…), and notes carry `album_info` (type, year, track count, about), shown in an Album section; the backfill also fills missing albums. `for_ui()` (used by `MusicApi.info` and `mobile_media.info`) adds `related` counts, so artist, collaborator, producer, album and year bubbles under the title (and credit values) are only links when other saved songs share them. |
| `media_control_tool.py` | Freeda's `media` tool: from the phone it emits a `media` event (play/pause/next/like…) that the phone's queue executes; from the Mac it falls back to the desktop player. Events travel through `Surface.emit` (`surface.py`) / `mobile_bridge.push_event`. |
| `media_player.py`, `media_tools.py`, `audio_client.py`, `dictate.py`, `transcribe_mobile.py` | Media playback/search windows and dock; PyClaw music/video tools; speech output; desktop dictation; mobile audio transcription worker. |
| `identity_tools.py`, `freeda_memory.py` | Identity/contact/working-memory tools and long-term recall tools. Identity and contact records plus working memory use `~/.pyclaw/`; long-term recall wraps `aimemory-mcp-server` and defaults its SQLite database to `./recall/aimemory.db` (or `AIMEMORY_DB`). |
| `skill_tools.py` | Procedural memory: a reviewed catalog of reusable procedures (`~/.pyclaw/freeda_skills.md`, plus `<project>/.freeda/skills.md`, overridable with `FREEDA_PROJECT_DIR`). Only `active` skills are injected into the system prompt (id + "use when"); `skill_read` loads a full recipe, `skill_add` asks for approval before writing (the card offers "Save draft" or "Save & activate"), `skill_used` logs the outcome and the evidence that verified it. Review drafts with `python skill_tools.py list \| promote <id> \| demote <id> \| remove <id> \| history`. |
| `meta_tools.py` | Self-inspection tools available in `chat` and `plan`: `list_all_tools` reports every discovered tool grouped into active / blocked-by-mode (naming the modes that enable each) / not-opted-in, so Freeda can say "I have that, but only in work mode"; `list_all_skills` lists the whole skill catalog (drafts included) with each skill's "use when" line. Both are read-only and reuse `agent.discover_tools`/`select_tools` and `skill_tools.all_skills`. |
| `approvals.py` | Generic human-approval broker shared by any tool that must ask first: `request_approval(...)` blocks the asking thread and returns an `ApprovalDecision`. Requests are presented by whichever UI registered a sink (today the workspace approval card, which raises the window through a presenter callback); with no UI it falls back to a terminal prompt, and otherwise the request is denied — never silently approved. A request may carry extra affirmative `options` (rendered as additional buttons); the chosen id comes back as `ApprovalDecision.option`, so a caller can act differently from a plain approve. Requests time out (300s) and are denied when the UI detaches. |
| `jira_client.py`, `jira_tools.py` | Jira REST client and PyClaw tools for search, read, and explicitly requested issue creation. |
| `mobile_bridge.py` | Primary phone bridge: WebSocket auth, chat forwarding into `assistant.ask`, event streaming, transcription worker dispatch, and port ownership handling. `mobile_client.py` is an older/simpler bridge implementation that remains alongside it. |

### 3.3 CLI package (`freeda-cli/`)

The CLI is packaged separately with console entry point `freeda = freeda_cli:main`. The parser is in `freeda_cli.py`; focused command modules handle configuration/state, backend detection/start, power control, status, wake, agent launch, OpenCode model selection, exit, and refresh. Configuration is loaded by `freeda_cli_config.py`, process/network helpers live in `freeda_cli_utils.py`, and backend implementations live in `freeda_cli_backends.py`. `freeda_cli_opencode.py` owns the OpenCode server Freeda starts, and `freeda_cli_logs.py` captures and renders the output of the processes wake launches.

| Module | Responsibility |
|---|---|
| `freeda_cli.py` | Parser and dispatch for CLI commands. |
| `freeda_cli_config.py`, `freeda_cli_utils.py` | Config resolution, runtime state, process checks, port checks, URL and executable helpers. |
| `freeda_cli_backends.py`, `freeda_cli_power.py`, `freeda_cli_status.py` | Detect and manage MLX, llama.cpp, Ollama, and LM Studio; report config and health. |
| `freeda_cli_wake.py`, `freeda_cli_agent.py` | Start/check backend then launch desktop app or terminal agent in the CLI's interpreter. Wake contains an MLX-VLM fallback path and captures child output per run. |
| `freeda_cli_logs.py` | Per-run log capture and rendering for `freeda wake`: one section per process, plus `--debug-mode` banners on the terminal. |
| `freeda_cli_opencode.py` | Lifecycle for the `opencode serve` instance Freeda owns (start/ensure/stop, `~/.freeda/opencode.json`). |
| `freeda_cli_exit.py`, `freeda_cli_refresh.py` | Close the running orb process or close and relaunch it while leaving the backend running. |
| `freeda_cli_code_brain.py`, `opencode_model.py` | Set/read the model used by OpenCode code mode. |
| `freeda-cli/README.md` | CLI install, configuration, command, and troubleshooting notes. |

The CLI has no declared runtime dependencies. `freeda wake` and `freeda agent` need the desktop/agent source and its runtime dependencies available from the same Python environment. The root README contains the fuller MLX/Qwen setup guide.

### 3.4 Mobile application (`freeda-mobile/expo-freda-mobile/`)

This is an Expo Router project with routes under `src/app/`, reusable UI under `src/components/`, and gateway/orb helpers under `src/lib/`. The home route and `OrbView.tsx` present the assistant orb; `gateway.ts` handles the bridge protocol; `config.ts` stores client-side connection settings; `explore.tsx` is a separate route. App images and orb page data are in `assets/`. Its README is still the generic Expo starter guide, not a Freeda-specific connection guide.

The Python bridge expects `connect`, `chat.send`, and `audio.transcribe` requests in its current request envelope, and emits state/activity events and responses. Default bridge port is 18789. Authentication uses `FREEDA_MOBILE_TOKEN` if set, otherwise the code currently falls back to the development token `freeda-dev-token-12345`; the bridge binds to `0.0.0.0`. Treat this as development-oriented and configure a private token on a trusted network.

## 4. Mode and Provider Behavior

Mode definitions are in `context.py`; the assistant and client apply them when forming PyClaw turns. Which device the mode belongs to is in `surface.py`: the Mac's windows share one mode, the phone keeps its own in `~/.freeda/mobile_mode.json`, and `switch_mode` moves only the mode of the device that asked.

| Mode | Model path | Tools / behavior |
|---|---|---|
| `chat` | PyClaw default provider/model from `~/.pyclaw/pyclaw.json` | Identity/contact lookup, long-term recall, and the meta self-inspection tools (`list_all_tools`, `list_all_skills`). The prompt is intended for ordinary conversation; tool availability is constrained by the mode list. |
| `plan` | PyClaw default provider/model | Identity/contact and recall, read-oriented filesystem tools, session working-memory tools, and the meta self-inspection tools (`list_all_tools`, `list_all_skills`). |
| `work` | PyClaw default provider/model | Full tool set remaining after the configured discovery filters. |
| `code` | OpenCode CLI/model | OpenCode handles code-agent tool access; Freeda's own PyClaw tools are not passed in this mode. |

`chat_no_think()` and `summarize()` use the local OpenAI-compatible endpoint for short one-shot jobs such as news summaries. Its endpoint/model come from the Freeda backend config and `FREEDA_LOCAL_*` overrides; interactive provider/model selection remains a separate path. The exact default-provider configuration shape belongs to the user's `~/.pyclaw/pyclaw.json`, which is not in this repository.

**Code mode specifics.** `agent.stream_opencode` runs `opencode run --format json` and translates OpenCode's JSONL events into Freeda's `text`/`reasoning`/`tool_start`/`tool_end`, so code-mode tool calls and their real output appear in the workspace like any other tool. Because that subprocess is non-interactive it cannot answer OpenCode permission prompts, so Freeda passes `--auto` (an explicit `"deny"` rule in `opencode.json` is still enforced); set `FREEDA_OPENCODE_AUTO=0` to omit it. Stopping a turn is a real abort: the workspace Stop button reaches `assistant.stop()` → `LocalLMClient.abort()`, which cancels the in-flight future and, for code mode, terminates the `opencode` child process. Ephemeral one-shots (widget summaries, titles) are deliberately not abortable.

Tool discovery and filters are implemented in `agent.py`. The module includes native Jira, media, email, identity/contact, working-memory, long-term-memory, procedural-memory (`skill_*`) and meta self-inspection (`list_all_tools`, `list_all_skills`) tools, plus optional tools discovered from PyClaw modules. Check the current code and mode allowlists before assuming every discovered tool is active in every mode.

## 5. Configuration and Data

### 5.1 Configuration sources

| Source | Purpose |
|---|---|
| `.env` | Local environment values loaded by the desktop app. Keep credentials local; `.env` is ignored. |
| `freeda.config.json` | Local backend configuration; ignored. `freeda.config.example.json` is the portable template. CLI also supports `~/.freeda/config.json` and environment overrides. |
| `~/.pyclaw/pyclaw.json` | User-level PyClaw provider/model and default agent mode. Used by interactive PyClaw paths. |
| `~/.pyclaw/freeda_modes.json` | Runtime/fallback mode settings, according to `context.py`. |
| `~/.freeda/run.json` | CLI-managed process state, including backend/app process information. |
| `~/.freeda/opencode.json` | CLI-managed state for the `opencode serve` instance Freeda starts (host, port, pid, password; mode `0600`). |
| `~/.freeda/logs/wake-<timestamp>.log` | Per-run `freeda wake` capture of the app's (and fallback backend's) diagnostics, one section per process. The newest 20 runs are kept. |
| `~/.pyclaw/freeda_identity.md`, `freeda_contacts.md`, `freeda_working.md` | Local identity, contacts, and session working-memory data managed by `identity_tools.py`. |
| `~/.pyclaw/freeda_skills.md`, `freeda_skill_history.jsonl` | Global procedural-memory catalog and its append-only execution log, managed by `skill_tools.py`. Project-scoped skills live in `<project>/.freeda/skills.md`. |
| `./recall/aimemory.db` | Long-term recall database, configurable with `AIMEMORY_DB`. `recall/` is ignored. |
| `saved.json`, logs, generated assets and local databases | Local app state or machine artifacts; ignored or untracked in the current workspace. |

### 5.2 Key environment variables observed in source

| Variable | Purpose |
|---|---|
| `FREEDA_BACKEND`, `FREEDA_HOST`, `FREEDA_PORT`, `FREEDA_MODEL` | CLI backend/config overrides. |
| `FREEDA_LOCAL_BASE_URL`, `FREEDA_LOCAL_MODEL`, `FREEDA_LOCAL_API_KEY` | One-shot local OpenAI-compatible model endpoint/model/key. |
| `FREEDA_AGENT_PATH` | Override location of `agent.py` loaded by the client. |
| `FREEDA_MAX_TOKENS`, `FREEDA_MAX_TURNS`, `FREEDA_MODEL_EXTRA`, `FREEDA_THINK_MODE`, `FREEDA_ENABLE_THINKING`, `FREEDA_FRESH_SESSION`, `FREEDA_DEBUG`, `FREEDA_OPENCODE_TIMEOUT`, `FREEDA_TIMEOUT_RETRIES`, `FREEDA_CODE_TIMEOUT_RETRIES`, `FREEDA_OPENCODE_RETRIES`, `FREEDA_OPENCODE_MODEL`, `FREEDA_OPENCODE_AUTO` | Agent/client generation, session, debugging, and timeout continuation behavior. |
| `FREEDA_TTS`, `FREEDA_VOICE_INDEX` | Desktop speech behavior and voice selection. |
| `FREEDA_MOBILE_TOKEN`, `FREEDA_ASR_PYTHON` | Mobile bridge authentication and transcription interpreter selection. |
| `AIMEMORY_DB` | Long-term memory database path. |
| `JIRA_SITE`, `JIRA_BASE_URL`, `JIRA_URL`, `JIRA_SERVER`, `JIRA_HOST`, `JIRA_DOMAIN`, `JIRA_EMAIL`, `JIRA_TOKEN`, `JIRA_BOARD_ID`, `JIRA_JQL` | Jira endpoint, credentials, board, and query. |
| `RECENT_ROOT`, `FREEDA_MEDIA_STATE`, `FREEDA_YT_CLIENTS` | Recent-work root, media persistence, and YouTube client selection. |

Other provider-specific variables may be read by individual provider branches. Search their module before deploying or documenting credentials. Never copy values from local configuration into this atlas.

## 6. Other Applications and Supporting Files

### 6.1 Standalone widgets and older generations

| Files | Notes |
|---|---|
| `main.py`, `news_widget.py`, `rss.py`, `cache.py` | Standalone RSS/news implementations and summary cache; separate from the news panel embedded in `freeda.py`. |
| `weather_widget.py` | Standalone weather/clock app; the desktop dashboard also has its own version. |
| `system_widget.py`, `metrics_widget.py` | Two standalone system-monitor variants; Freeda also embeds its system panel. |
| `jira_widget.py`, `recent_work_widget.py` | Older standalone Jira/recent-file interfaces; different from the modules used by the composite app. |
| `youtube.py` | Legacy media implementation retained in the tree; current composite app imports `media_player.py`. Verify old launcher references before removal. |
| `mobile_client.py` | Earlier bridge implementation; `mobile_bridge.py` contains the more complete current implementation, including audio support and safer port ownership logic. |

### 6.2 Prototypes, helpers, experiments, assets

| Files | Notes |
|---|---|
| `github.py`, `ide.py`, `jira.py`, `notes.py` | Standalone UI prototypes with mock interactions; these are distinct from the connected Jira modules. |
| `apply_freeda_patch.py`, `apply_mini_orb_patch.py` | Source-rewriting scripts; can modify another file and should be inspected before use. |
| `test_jira.py` | Manual Jira connectivity check; not an automated suite. |
| `g4vtest.py`, `hello_iskg.py`, `load-mlx-whisper.py`, `ytsearch.py` | Experiments or small utilities, not the primary startup path. |
| `freeda_face_ascii.txt`, `freeda_face_ascii_100.txt`, `freeda_orb_ascii.txt`, `freeda-face.png`, `freeda-rings.png` | Face/orb artwork and generated image assets. The text and PNG patterns are ignored by `.gitignore`; verify distribution needs before expecting them in a clone. |
| `pyclaw/` | Local PyClaw source checkout with its own `.git`; excluded from the parent repo. Runtime requirements pin PyClaw to a Git revision. Treat it as an external dependency checkout, not part of Freeda's tracked source. |

## 7. Build, Run, and Verification

### Desktop and CLI

- `python freeda.py` starts the composite desktop application.
- `python agent.py` starts the terminal agent; it requires an interactive terminal.
- `freeda detect`, `freeda config`, `freeda status`, `freeda power up`, `freeda power down`, `freeda wake`, `freeda agent`, `freeda exit`, and `freeda refresh` are the main CLI flows.
- Install CLI in the app environment with `python -m pip install --no-build-isolation -e ./freeda-cli`.
- Apple Silicon MLX/Qwen installation and troubleshooting are documented in `README.md`.

### Mobile

- Install JS dependencies in `freeda-mobile/expo-freda-mobile` with `npm install`.
- Start Expo with `npx expo start` or the package scripts (`npm run ios`, `npm run android`, `npm run web`).
- Start the local assistant bridge separately with `python mobile_bridge.py`; set `FREEDA_MOBILE_TOKEN` consistently in the bridge and client configuration, and use a reachable LAN address for a phone.

No tests or app builds were run for this atlas refresh. The repository has no discovered automated test runner or CI workflow. The mobile package declares `npm run lint`, but that command was not run.

## 8. Current Repository Shape and Risks

- The repository root is now `freeda-ai`; the previous atlas described a different path and older module set.
- At scan time there are 44 top-level Python modules and 12 CLI Python modules; top-level Python source totals about 21,600 lines (excluding CLI/mobile sources). Largest current modules include `freeda.py` (~2,348 lines), `media_player.py` (~2,074), `mini_orb.py` (~1,429), `orb_widget.py` (~1,334), `freeda_tui.py` (~1,247), and `local_qwen_client.py` (~1,062).
- Root `requirements.txt` is a fully pinned environment snapshot and contains editable Git references. It may not be portable across OS, Python versions, or CPU architectures. Dependency scope is not split into desktop/mobile/MLX extras.
- The mobile README remains the Expo starter template, so it does not explain Freeda bridge setup or connection configuration.
- The bridge currently has a development fallback token and binds on all interfaces. Set a private token and run it only on a trusted network; consider making the token mandatory before broad distribution.
- The ignored text/art assets are used by `freeda_tui.py` but may not be included in a clean checkout. Decide which artwork is source and which is generated, then track or bundle the required source asset.
- Multiple generations of widgets and bridge code coexist. Their overlapping names make it easy to edit a standalone implementation instead of the one wired into Freeda.
- No Python automated test suite, documented type/lint setup, or CI workflow was found. There are many untracked files in the working tree; they were not added or removed during this scan.

## 9. Git Context

At the time of the scan, the repository was on `main` at commit `da3309a` (`feat: add 'freeda refresh' to close and re-wake the orb`), with recent commits for `freeda exit`, SQLite ignore rules, orb UI adjustments, and a requirements refresh. The working tree had no reported tracked modifications in `git status --short`, but many local untracked assets and files were present. This atlas describes the inspected working tree and should be refreshed as files are added or moved.

## 10. File Index

### Main desktop and agent

- `freeda.py` — desktop window composition and embedded dashboards.
- `assistant.py`, `context.py`, `local_qwen_client.py`, `agent.py`, `freeda_tui.py` — assistant lifecycle, mode policy, model adapter, PyClaw REPL, terminal UI.
- `mini_orb.py`, `orb_widget.py` — mini reasoning/input orb and main animated orb.
- `freeda_memory.py`, `identity_tools.py` — long-term recall and identity/contact/session working-memory tools.
- `skill_tools.py`, `approvals.py` — reviewed procedural-memory catalog and the shared approval broker tools use before acting.
- `jira_client.py`, `jira_tools.py` — Jira REST and assistant tools.
- `media_player.py`, `media_tools.py`, `audio_client.py`, `dictate.py`, `transcribe_mobile.py` — media and audio.
- `recent_work.py`, `cache.py`, `rss.py` — current recent-file and shared data helpers.

### Mobile

- `mobile_bridge.py` — current Python WebSocket gateway.
- `mobile_client.py` — earlier bridge implementation.
- `freeda-mobile/expo-freda-mobile/src/app/` — Expo Router screens.
- `freeda-mobile/expo-freda-mobile/src/components/` — orb and reusable components.
- `freeda-mobile/expo-freda-mobile/src/lib/` — gateway protocol, config, and orb-page helpers.
- `freeda-mobile/expo-freda-mobile/package.json`, `package-lock.json`, `app.json` — Expo setup and dependency lock.

### CLI

- `freeda-cli/pyproject.toml` — package metadata and console entry point.
- `freeda-cli/freeda_cli.py` — CLI command parser.
- `freeda-cli/freeda_cli_config.py`, `freeda_cli_utils.py`, `freeda_cli_backends.py`, `freeda_cli_power.py`, `freeda_cli_status.py`, `freeda_cli_wake.py`, `freeda_cli_logs.py`, `freeda_cli_opencode.py`, `freeda_cli_agent.py`, `freeda_cli_code_brain.py`, `freeda_cli_exit.py`, `freeda_cli_refresh.py`, `opencode_model.py` — command and backend modules.
- `freeda-cli/README.md` — CLI guide.

### Standalone apps, prototypes, docs, and config

- Standalone widgets: `main.py`, `news_widget.py`, `weather_widget.py`, `system_widget.py`, `metrics_widget.py`, `jira_widget.py`, `recent_work_widget.py`, `youtube.py`.
- UI prototypes: `github.py`, `ide.py`, `jira.py`, `notes.py`.
- Utilities/experiments: `ytsearch.py`, `test_jira.py`, `g4vtest.py`, `hello_iskg.py`, `load-mlx-whisper.py`, `apply_freeda_patch.py`, `apply_mini_orb_patch.py`.
- Project documentation: `README.md`, `docs/PROJECT_ATLAS.md`, `docs/REPOCLEANUP.md`, `docs/machine-specs.txt` (local/hardware note).
- Dependencies/config: `requirements.txt`, `constraints.txt`, `freeda.config.example.json`, ignored `.env` and `freeda.config.json`, `mcp.json` (local tool config).
