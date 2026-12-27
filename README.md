# Freeda — AI Agent & Assistant

Freeda is an AI agent and desktop assistant. You can talk to it through the large orb or the mini orb, choose Brain and Work modes, and use its connected tools to work with Jira and local files. Freeda can speak its responses, summarize news locally with Qwen, and control its media player.

Freeda's desktop interface is built from several `pywebview` windows: the assistant orbs, clock and weather, system metrics, Jira, news, recent files, and media controls. The folder also contains separate utilities and interface prototypes; those are identified below so they are not mistaken for integrated agent capabilities.

## Start Freeda

Launch Freeda through its CLI (or directly as a package script):

```bash
freeda wake            # the big orb
freeda wake dashboard  # the full desktop set
# or directly:
python app/freeda_app/surfaces/freeda.py
```

Freeda loads local settings from `.env` when present. Its weather, system, Jira, news, and recent-file panels start their background refresh workers as the windows finish loading.

### Assistant and models

- All interactive routes use the default provider and model from `~/.pyclaw/pyclaw.json`. Brain and Work modes control tool access; they do not select a separate provider. News summaries always use the local Qwen server configured in `freeda.config.json`, regardless of the PyClaw provider selection.
- The assistant can speak responses using `pyttsx3`. Set `FREEDA_TTS=0` to disable speech.
- The native Jira tools let the assistant search issues, read a ticket, and create an issue when explicitly asked. They use the Jira credentials listed under Configuration.

To use local Qwen for news summaries, start the backend configured in `freeda.config.json`. `FREEDA_LOCAL_BASE_URL` and `FREEDA_LOCAL_MODEL` can override its endpoint and model. To use a different provider for interactive assistant conversations, set it as the default in `~/.pyclaw/pyclaw.json`.

## Setup

The repository is a **uv workspace** with three member packages: `core/` (freeda-core —
the kernel), `app/` (freeda-app — surfaces, bridges, workers, tools, integrations) and
`freeda-cli/` (the control-panel CLI). Python 3.12, macOS-targeted (Apple silicon for
the local MLX models). One command builds the whole environment, locked by `uv.lock`:

```bash
uv sync --all-packages --all-extras
```

That creates `.venv` with everything: `pywebview`, `requests`, `psutil`, `python-dotenv`,
`pyttsx3`, `yt-dlp`, the media and model stack, and PyClaw (`openclaw-py`) for the
agent-backed routes and Jira tools. Activate it with `source .venv/bin/activate` or
prefix commands with `.venv/bin/`.

pip users instead install the compiled layers in `requirements/` — see
`requirements/README.md` — or install the members individually in dependency order
(`core`, then `app`, then `freeda-cli`). On macOS, `pywebview` may also require its
platform GUI dependencies.

## Freeda CLI: local model server

The `freeda` command in `freeda-cli/` starts and detects an inference backend. On Apple Silicon Macs, it can run the local Qwen3.5 MLX model used by this project. The CLI and the MLX server must be installed in the same Python environment so `freeda` can find `mlx-openai-server`.

### Install on Apple Silicon

Qwen3.5 support requires a recent `mlx-lm`. Use Python 3.12 for this environment; current `mlx-openai-server` releases require Python 3.11 or 3.12. From the project root, create a virtual environment if you do not already have one, activate it, then install the CLI and server:

`uv sync --all-packages --all-extras` (see Setup) already installs the CLI and the
MLX server into the same `.venv` — nothing further is needed. With pip instead:

```bash
python -m pip install --no-build-isolation -e ./freeda-cli
python -m pip install mlx-openai-server
```

`--no-build-isolation` uses the setuptools already installed in the environment. Check that it has the expected versions and architecture:

```bash
python --version
python -m pip show mlx-openai-server mlx-lm
```

The MLX server should be version 1.8.1 or newer, with `mlx-lm` 0.30.7 or newer for Qwen3.5. MLX requires an Apple Silicon Mac. Keep the model downloaded in LM Studio; the CLI uses its local model folder and does not need LM Studio's server to be running.

### Configure and use

Copy `freeda.config.example.json` to `freeda.config.json` and edit it. Point `model` at the local MLX model directory, and choose the backend host and port:

```json
{
  "backend": "mlx",
  "model": "/absolute/path/to/Qwen3.5-9B-MLX-4bit",
  "host": "127.0.0.1",
  "port": 8000
}
```

The CLI also accepts `FREEDA_BACKEND`, `FREEDA_MODEL`, `FREEDA_HOST`, and `FREEDA_PORT` environment overrides. With the virtual environment active, use:

```bash
freeda detect       # show installed backends
freeda config       # show the selected configuration
freeda power up     # start the configured backend
freeda status       # inspect the configured endpoint, PID, and model health
freeda power down   # stop the managed backend
freeda wake         # start the backend if needed, launch the big orb, and return to the shell
freeda wake mini    # ...the launcher orb alone (full panel + quick input)
freeda wake full    # ...both orbs (launcher + big)
freeda wake dashboard  # ...everything: both orbs + clock/system/Jira/news/recent + workspace
freeda wake workspace  # ...the full workspace window
freeda wake agent      # ...the terminal agent, in the foreground
freeda restart         # restart every open surface in place (same PID, same place)
freeda restart music   # ...one surface: workspace, terminal, radio, music, video, movie
```

When it starts, the MLX server provides an OpenAI-compatible API at `http://127.0.0.1:8000/v1`. `freeda wake` launches `freeda.py` with the same Python environment as the `freeda` command, so install the CLI and app dependencies in `.venv`. The backend stays running after the app exits; stop it with `freeda power down`.

By default a GUI variant is launched **detached**: `freeda wake` returns to the shell promptly and the app keeps running in the background, with its output captured to `~/.freeda/logs/wake-*.log`. Close it with `freeda exit`. Add `--debug-mode` (`-d`) to stay attached and stream the app's diagnostics live, one process at a time — this includes `freeda wake workspace --debug-mode`. `freeda wake agent` is the exception: it always runs the terminal agent in the foreground because that variant owns the terminal.

`freeda restart [surface|all]` reloads the desktop windows **in place**: each surface arms a SIGHUP handler that `os.execv`s the same script, so the process keeps its PID, its process group and its place on screen (the window geometry is remembered in `~/.freeda/<surface>-window.json`; the media players remember one rectangle per UI mode in `~/.freeda/<surface>-<mode>-window.json`, so a restart while minimised and a restart while full never reopen each other's size). Use it for the workspace, terminal, radio, music, video and movie windows — the same reload is available per command as `freeda wake workspace restart`, `freeda radio restart`, `freeda music restart`, `freeda video restart` and `freeda movie restart` (run as `python <script>.py` these are driven by the same handler). With no argument, or `all`, only the surfaces that are already open are restarted; a named surface that is closed is launched instead.

`freeda wake` opens only the big orb page, with its full UI (input, mic, mode switch, speech, and turns). `freeda wake mini` opens only the launcher orb, with its reasoning panel and quick input; `freeda wake full` opens both orbs; and `freeda wake dashboard` opens the whole desktop set (both orbs, the clock, system, Jira, news, and recent-work widgets, and the workspace overlay). The flags `--mini`, `--full`, and `--dashboard` are equivalents. With a single orb (`wake` or `wake mini`) there is nothing else to stack, so clicking the launcher orb brings it forward rather than cycling window layering; in `full` it stacks the big orb, and on the dashboard it stacks the whole set. Tool approvals only get a card in dashboard mode (the workspace owns that UI), so elsewhere they fall back to the terminal prompt.

### Troubleshooting MLX/Qwen3.5

- **`freeda detect` finds MLX but startup fails:** confirm `freeda` is running from the same activated environment that contains `mlx-openai-server`. `freeda detect` prints the executable path; it should point inside this project's `.venv/bin/`.
- **Qwen3.5 model type is unsupported:** check `python -m pip show mlx-lm mlx-openai-server`. Older installations such as `mlx-lm 0.25.3` do not support Qwen3.5. Upgrade the packages inside the active Python 3.12 environment with `python -m pip install --upgrade mlx-openai-server`.
- **Port 8000 is already in use:** find the listener with `lsof -nP -iTCP:8000 -sTCP:LISTEN`. If it is an old Freeda/MLX server, stop that process with `kill <PID>` (replace `<PID>` with the PID shown by `lsof`) and try `freeda power up` again. If it is another service you need, change `port` in `freeda.config.json`, for example to `8001`.
- **`freeda power up` only says the server did not come up:** run the full launch command printed by Freeda directly in the terminal. For the default model and port, it is:

  ```bash
  .venv/bin/mlx-openai-server launch \
    --model-path "$HOME/.lmstudio/models/lmstudio-community/Qwen3.5-9B-MLX-4bit" \
    --host 127.0.0.1 \
    --port 8000
  ```

  This shows the server's actual startup error. If it reports that the address is already in use, check which process owns that port as described above. If it completes startup and continues running, the model loaded successfully; leave that terminal open while using the server.
- **Freeda reports success but you are unsure which server answered:** check the listener with `lsof -nP -iTCP:8000 -sTCP:LISTEN`. The CLI reports success when the configured port becomes reachable, so an existing listener may be the one serving requests.
- **`freeda status` says there is no state file while a server is running:** status checks the configured port and `/v1/models` endpoint even when the CLI has no saved PID record. `freeda power down` can also discover and stop a matching configured backend process; it leaves unrelated processes on that port alone.
- **`freeda wake` reports a missing Python module:** check that `which freeda` points to `.venv/bin/freeda`, then install Freeda's app dependencies in that same environment. `wake` launches `freeda.py` with the interpreter used by the CLI.
- **Need to use another backend:** set `backend` in `freeda.config.json` to `lmstudio`, `ollama`, or `llamacpp`; install and configure that backend separately. Use `freeda power up --help` to see command-line overrides.

## Configuration

Set values in your shell or a local `.env` file. Do not commit credentials.

| Variable | Purpose |
|---|---|
| `FREEDA_LOCAL_BASE_URL` | Optional override for the local model server API base URL. Otherwise it is built from `host` and `port` in `freeda.config.json`. |
| `FREEDA_LOCAL_MODEL` | Optional override for the model ID. Otherwise the `model` in `freeda.config.json` is used. |
| `FREEDA_LOCAL_API_KEY` | Optional API key for the local OpenAI-compatible endpoint; defaults to `lm-studio`. |
| `JIRA_SITE` | Jira Cloud site, such as `your-domain.atlassian.net`. |
| `JIRA_EMAIL` | Jira account email for API-token authentication. |
| `JIRA_TOKEN` | Jira API token. Required for Jira dashboard data and assistant tools. |
| `JIRA_BOARD_ID` | Jira board to display; defaults to `1`. |
| `JIRA_JQL` | Optional JQL filter for the dashboard. |
| `RECENT_ROOT` | Folder scanned by Recent Work; defaults to `~/Documents`. |
| `FREEDA_TTS` | Set to `0` to disable spoken replies; enabled by default. |
| `FREEDA_MEDIA_STATE` | Optional path for saved media queues and preferences. |

Freeda loads `.env` before importing its feature modules. If you launch `agent.py` separately, note that Jira's client captures some environment values during import; export the Jira variables in the shell before starting it.

### Three brains (base, think, code)

Freeda routes each kind of work to a *brain*:

| Brain | Serves |
|---|---|
| `base` | chat mode, the lean/direct path, widget summaries, session titles |
| `think` | plan + work modes (the tool loop) |
| `code` | code mode — the model OpenCode runs |

Each brain is an ordered chain of `{provider, model}` candidates; the first available one is active. Set the chains from the CLI or in `~/.freeda/config.json`:

```sh
freeda brain                                    # show all three brains, with live usage/limits per key
freeda brain --fresh | --no-usage               # re-read usage (else cached 5 min) | skip network reads
freeda brain base mlx qwen/qwen3.5-9b           # set the base brain's provider/model
freeda brain think tokenharbor deepseek-v4.1-flash:free
freeda brain code tokenharbor deepseek-v4.1-flash:free   # also sets OpenCode's model
freeda brain base --chain mlx,tokenharbor,openrouter     # reorder the chain
freeda brain keys tokenharbor k1 k2 k3          # store a provider key pool
freeda brain health [brain]                     # candidate availability and cooldowns
freeda brain import-pyclaw                      # copy pyclaw.json keys into the secrets file
freeda brain import-opencode                    # pull OpenCode's ApiKeys pools in
freeda brain reset [brain]                      # clear failure cooldowns
```

`freeda brain code ...` also writes `~/.config/opencode/opencode.json`, so OpenCode itself runs the chosen model. Chains live in `~/.freeda/config.json` (per-machine) and override `freeda.config.json`. `freeda brain health` is the read-only view: it marks the active candidate `●`, a cooling one `✕`, and prints the secrets-file and state paths.

#### Provider keys live in `freeda.secrets.json`

Provider `baseUrl` and keys resolve from, in order of precedence:

1. the git-ignored **`freeda.secrets.json`** in this workspace (`FREEDA_SECRETS` overrides the path),
2. `~/.pyclaw/pyclaw.json`,
3. `~/.config/opencode/opencode.json`.

Because the secrets file wins and merges the others, `opencode.json` can stay essentially key-free — Freeda keeps only the single active key that code-brain rotation writes, while the whole pool stays available to every brain. Copy `freeda.secrets.example.json` to `freeda.secrets.json` and fill in your keys, or build it from what you already have:

```sh
freeda brain import-pyclaw      # copy ~/.pyclaw/pyclaw.json provider keys into the secrets file
freeda brain import-opencode    # move opencode.json ApiKeys pools in, one active key left behind
```

The file is written `0600` and is ignored by git.

#### Local model ids

Local servers (LM Studio / mlx) only answer to the full model path, not the friendly name. When a candidate's `baseUrl` is local, Freeda maps the model through `freeda.config.json`: the top-level `id` or an `extras[key].model` entry is resolved to the served path. So a base brain can stay `mlx qwen/qwen3.5-9b` while the server is handed `/Users/…/lmstudio-community/Qwen3.5-9B-MLX-4bit`. Cloud providers are left untouched.

#### Fallback and rotation

A provider entry may carry an `apiKeys` pool; each key becomes a candidate, so one brain falls through several keys of one provider before moving to the next provider:

```json
"tokenharbor": { "baseUrl": "https://tokenharbor.ai/v1",
                "apiKey": "k1", "apiKeys": ["k1", "k2", "k3"] }
```

When a turn fails with a token-limit, auth, or server error, Freeda cools that candidate, promotes the next viable one, rewrites the winner back into `freeda.secrets.json` (base/think) or `opencode.json` (code), and reports `brain_switch`. It also checks a provider's `dailyTokenBudget` against `~/.pyclaw/usage/usage.jsonl` *before* calling it. A rate-limited key cools until the reset the provider names (TokenHarbor's "comes back on …", OpenRouter's `X-RateLimit-Reset`, "try again in …"), capped at 8 days; otherwise it backs off exponentially. Failover is seamless mid-conversation: the transcript stays on the conversation's file whichever provider answers, a failed attempt that ran nothing is rewound so the next key gets the prompt once, and one that already ran tools (or opened an OpenCode session) is continued by the next key instead of redone. A turn that times out or stalls (no OpenCode output for `FREEDA_OPENCODE_IDLE_TIMEOUT`, default 180s, while no tool is running) is retried on one other key, not every key. If no other key is left, a timed-out turn continues in the same session across Chat, Work, Plan, and Code, using that provider’s continuation mechanism and streamed partial text. Freeda retries once by default (`FREEDA_TIMEOUT_RETRIES`); `FREEDA_CODE_TIMEOUT_RETRIES` and `FREEDA_OPENCODE_RETRIES` remain supported when the generic setting is unset. A "Request timed out — continuing" notice replaces the error block. To keep code turns fast, a Freeda conversation starts a fresh OpenCode session every `FREEDA_OPENCODE_SESSION_TURNS` turns (default 25), seeded with the recent conversation, instead of re-reading an ever-growing one. Cooldowns live in `~/.freeda/brain_state.json`; `freeda brain` marks a cooling candidate `✕` with its remaining time, and `freeda brain reset` clears them.

`freeda brain import-opencode` moves every provider's `ApiKeys` pool out of `opencode.json` into the secrets file, leaving one active key behind — the way to "free" `opencode.json` while keeping the pool available to all brains.

#### Codex account rotation

When code mode runs on Codex, Freeda can rotate through ChatGPT accounts saved with [`codex-accounts`](codex-accounts-reference.md):

```sh
freeda codex chain frostykenya freddbyte fredomollo-acc   # rotation order (aliases)
freeda codex chain --all     # append every saved codex-accounts alias, keeping the order
freeda codex                 # chain, cooldowns, desktop account (also shown by `freeda brain`)
freeda codex check [alias]   # read quota (also refreshes tokens) and set cooldowns
freeda codex rotate [alias]  # move the head to the end, or promote alias
freeda codex reset [alias]   # clear cooldowns
freeda codex chain --off     # back to plain ~/.codex
```

The global `~/.codex` login is never swapped. Each alias runs in its own `CODEX_HOME` (`~/.freeda/codex-homes/<alias>`) holding only its `auth.json`; everything else links back to `~/.codex`, so config, skills and threads are shared and a thread resumes on whichever account is next. The alias the desktop app is signed into uses `~/.codex` directly. Refreshed tokens are copied back into `~/.codex-accounts/<alias>/auth.json`.

Each turn uses the first chain alias that isn't cooling down. Quota is read when the app-server starts on an account and from Codex's rate-limit updates; an exhausted account cools down until its window resets. A turn that fails with a usage-limit, rate-limit, or auth error cools the account and, if it hadn't run any tools, is retried on the next one. The chain lives under `codex_accounts` in `~/.freeda/config.json` and cooldowns in `~/.freeda/codex-accounts-state.json`.

Env overrides: `FREEDA_BASE_PROVIDER` / `FREEDA_BASE_MODEL` / `FREEDA_BASE_API_KEY` (and the same `_THINK_` / `_CODE_` forms), `FREEDA_SECRETS` for the key-store path, or `FREEDA_BRAINS` with the whole `brains` block as JSON. When no `brains` block is set, Freeda falls back to the active provider in `pyclaw.json` exactly as before.

## Other programs in this folder

| Command | Description |
|---|---|
| `python app/freeda_app/cli/agent.py` | Start Freeda's PyClaw agent in a terminal REPL. |
| `python app/freeda_app/surfaces/main.py` | Launch the standalone TechCrunch and Qwen news widget. This is separate from Freeda's dashboard. |
| `python app/freeda_app/surfaces/music_player.py` | Launch the standalone music player (`mini` for the compact bar). Also available as `freeda music` (`restart` reloads it in place). |
| `python app/freeda_app/surfaces/radio_player.py` | Launch the standalone radio mini player (`--full` for the saved-station list). Also available as `freeda radio` (`restart` reloads it in place). |
| `python app/freeda_app/surfaces/video_player.py` | Launch the standalone video player (`mini` for the compact bar; a URL or search opens it there). Full screen is F, and mini mode keeps playing in the thumbnail. Also available as `freeda video` (`restart` reloads it in place), and as a movie player with built-in search via `freeda movie` (run it with no title to browse movies and shows; series play too; `restart` reloads it in place). |
| `python app/freeda_app/surfaces/workspace.py` | Launch Freeda's full desktop workspace on its own: the chat UI with sessions, modes, the orb dock, and the diagnostics panel. Also available as `freeda wake workspace` (`off` closes it, `restart` reloads it, `status` reports it). The workspace opens without a backend; start one with `freeda power up` for local replies. |
| `python app/freeda_app/surfaces/ide.py` | Open Freeda Code, the standalone IDE (also embedded in the workspace as an overlay). It edits `FREEDA_PROJECT` or the current folder, with a file tree, editor, terminal, Freeda chat and a git panel (status, graph, branches, worktrees, stage, commit, switch, fetch, AI commit messages and reviews). |
| `python app/freeda_app/surfaces/github.py` | Open Freeda GitHub: pull requests, issues, Actions runs and the local repository graph, with Freeda reviews and triage. Everything on GitHub goes through your `gh` login; the Local tab works without it. Also available to Freeda through the `app` tool (`app open github`). |
| `python app/freeda_app/bridges/mobile_bridge.py` | Serve the Freeda phone app (`freeda-mobile/expo-freda-mobile`) on `ws://0.0.0.0:18789` (token `FREEDA_MOBILE_TOKEN`). See below. |

`jira.py` and `notes.py` launch standalone interface prototypes. Their mock controls do not connect to Jira or note storage; the actual Jira integrations are `app/freeda_app/integrations/jira_client.py` and `jira_tools.py` there, and the Jira panel embedded in `freeda.py`. `ide.py` and `github.py` are connected: they share the `gitkit` modules for real git and `gh` data, and the workspace embeds the IDE page directly.

### Freeda on your phone

The phone picks its own mode (Chat, Plan, Work or Code) without changing the desktop's. The choice (and the phone's own chat, if any) is saved in `~/.freeda/mobile_mode.json`, and until you pick one the phone follows the desktop. Both devices use the same configs: brains, keys, code backend, project folder and code conversation.

- **Launch screen:** the app opens on Freeda's face with recent chats and projects. From there you can start a new session, continue the desktop's chat, open a recent chat or project, or browse everything. Tap the Freeda title in a chat to come back.
- **Media (radio, music, video, movies):** tap **Media** on the launch screen or the music-note in the chat header. The Mac resolves the stream (`mobile_media.py`, `media.*` bridge methods) and the phone plays it, with a now-playing bar for audio and a full-screen player for video. Movie streams are relayed over your LAN through an HMAC-signed playlist relay. Restart `mobile_bridge.py` after updating.
- **One conversation:** by default, chat, plan and work turns from either device go into the transcript the desktop has open (published in `~/.freeda/shared_chat.json`). The phone loads recent history when it connects or switches mode. The desktop chat panel shows phone turns once you reopen the session.
- **Chats and projects:** the phone's menu lists the desktop's saved chats and code projects. Opening a chat, or starting a new one, gives the phone its own chat until you pick "Desktop's chat" again; the desktop's chat is not changed. Opening a project session switches to Code mode and makes that session the current code conversation on both devices, because the code folder and conversation are shared settings.
- **One turn at a time:** a turn waits while the other device is answering, and code turns wait while the other device is working in the same folder (locks live in `~/.freeda/locks`).
- **Approvals:** when a code-mode agent (OpenCode, Copilot or Codex) asks for permission during a phone turn, the phone shows an approval card. Cards still waiting when the phone reconnects are shown again; unanswered ones are denied when they time out (5 minutes by default).
- **Attachments:** the paperclip attaches photos, a new camera shot or files (up to 10 per message, 25 MB each). They are saved under `~/.freeda/attachments` and sent the same way as attachments from the desktop composer (see below).
- **Restart in place:** the bridge writes its PID to `~/.freeda/mobile_bridge.<port>.pid` and reloads itself on request — `python app/freeda_app/bridges/mobile_bridge.py --restart` (or SIGHUP, or the `bridge.restart` method from the phone). It waits for the current turn, warns connected phones with a `bridge_restarting` event and then `os.execv`s itself, so the PID and its child agents survive and the phone reconnects on its own. An agent running *inside* a phone turn can therefore reload the bridge it lives in. `--pid` prints the running PID, and `FREEDA_MOBILE_PORT` moves the bridge to another port for testing.

### Attachments in every mode

Files attached on the desktop or the phone reach every mode:

- **Code mode:** the selected agent gets the files themselves. OpenCode receives them as `--file` parts, Codex receives images as images and other files as paths, and Copilot receives them as file attachments.
- **Chat, Plan and Work:**
  - Images (PNG, JPEG, GIF, WebP, HEIC; resized to at most 2048 px) are shown to the model as images.
  - Text files are inlined, and so is text from PDF, DOCX, PPTX and XLSX files, up to 64 KB per file.
  - If the model cannot see images, Freeda says so in the chat ("This model can't see images") and resends the turn as text.
  - Transcripts keep the file paths, not the image data.

## Project map

The repository is a uv workspace; the root holds no loose Python modules:

- `core/freeda_core/` — the kernel: memory, sessions, access, coding agents, tasks, calendar.
- `app/freeda_app/surfaces/` — the pywebview surfaces: `freeda.py` (orb launcher and embedded widgets), `workspace.py` (desktop workspace), `mini_orb.py`, `orb_widget.py`, the media players (`media_player.py`, `music_player.py`, `radio_player.py`, `video_player.py`), `ide.py`, `github.py`, `terminal.py`, and the standalone widgets.
- `app/freeda_app/runtime/` — the turn machinery: `assistant.py`, `local_qwen_client.py` (model routing), `brains.py` (the base/think/code brain chains, `freeda brain`), `live_turn.py`, `context.py`, `approvals.py`.
- `app/freeda_app/cli/` — `agent.py`, the PyClaw terminal agent and TUI.
- `app/freeda_app/bridges/` — `mobile_bridge.py` (the phone bridge), `telegram_bridge.py`, `freeda_server.py`.
- `app/freeda_app/tools/` + `app/freeda_app/integrations/` — the agent tool layer; Jira (`jira_client.py`, `jira_tools.py`), gmail/brevo/m365, mpesa, career, media support.
- `app/freeda_app/workers/` — spawn-target workers (transcription, dictation, lyrics, notifications).
- `freeda-cli/` — the `freeda` command (backend power, wake, restart, brain, codex).
- `assets/` — the surfaces' HTML/CSS/JS frontends, extracted from the Python modules.
- `tests/` — the automated suite; `tests/harness/` — standalone harness scripts.
- `docs/PROJECT_REFERENCE.md` — structural reference; `docs/PROJECT_ATLAS.md` — detailed architecture (structure only, stale on status).

Files are capped at **700 lines** by project rule — enforced in the test suite and CI
(`scripts/check_file_length.py`); large modules are split into facade + leaf modules
that share the original import path.

## Troubleshooting

- **No local model response:** confirm the backend in `freeda.config.json` is running and `model` matches an ID exposed by its `/v1/models` endpoint.
- **Jira authentication fails:** verify `JIRA_SITE`, `JIRA_EMAIL`, and `JIRA_TOKEN`; the token must be an Atlassian API token.
- **Media search or playback fails:** check that `yt-dlp` is installed and the network is available.
- **A standalone demo looks disconnected:** that is expected for the `jira.py` and `notes.py` prototype windows; they are UI-only. `ide.py` and `github.py` are connected (see "Other programs in this folder").

## Tests and CI

The automated suite lives in `tests/` (1,800+ tests, fakes for every backend — no live
calls). Run it against your own baseline:

```bash
PYTHONPATH=. .venv/bin/python -m pytest tests/ -q
```

`uv.lock` is the complete dependency lockfile. CI (`.github/workflows/ci.yml`) lints
with ruff, compiles every module, enforces the file-length budget, and runs the suite
on macOS; six pre-existing failures are deselected there with a note — fix them, do not
extend the list.
