# Freeda CLI

The `freeda` command controls Freeda's inference backend and launches the desktop assistant.

## Install

From the project root, activate the project's virtual environment and install the CLI in editable mode. The CLI must use the same environment as the desktop app so `freeda wake` can import its dependencies.

```bash
source .venv/bin/activate
python -m pip install --no-build-isolation -e ./freeda-cli
hash -r
which freeda
```

The final command should resolve to `.venv/bin/freeda`. `--no-build-isolation` uses the environment's installed setuptools, avoiding a build-time download when network access is unavailable.

`pyproject.toml` lists each CLI module explicitly (`py-modules`), and an editable install resolves them through a map that is written once, at install time. **After adding a new `freeda_cli_*.py` module, re-run the editable install** so the map picks it up; otherwise importing that module fails with `No module named freeda_cli_<name>`. To avoid re-running the install every time, point the environment at the source directory once (from the project root):

```bash
printf '%s\n' "$PWD/freeda-cli" > .venv/lib/python3.12/site-packages/freeda_cli_src.pth
```

An editable install reads modules from the source tree, so edits apply immediately. A **`pipx install` copy install does not**: it snapshots the files into its own venv at install time, so later edits and new modules never reach the `freeda` command on `PATH`. The symptom is a command that works when run from the repo but is missing a flag, a row, or an entire subcommand when run as `freeda`. After changing `freeda-cli/`, either reinstall it or copy the changed modules into the pipx venv (from the project root):

```bash
pipx reinstall freeda-cli

# or, faster, copy the sources over the installed copies
SP="$(echo "$HOME"/.local/pipx/venvs/freeda-cli/lib/python3.*/site-packages)"
cp -p freeda-cli/freeda_cli*.py freeda-cli/opencode_model.py "$SP"/
```

`pipx list` shows which venvs are installed and where. Only re-sync a pipx install if `which freeda` points at `~/.local/bin/freeda` rather than `.venv/bin/freeda`.

## Configure

Create `freeda.config.json` in the project root. The CLI and local Qwen client read the same backend, host, port, and model settings.

```json
{
  "backend": "mlx",
  "host": "127.0.0.1",
  "port": 8000,
  "model": "/path/to/Qwen3.5-9B-MLX-4bit"
}
```

For MLX and Qwen3.5 on Apple Silicon, use Python 3.12 and install `mlx-openai-server` in this same virtual environment. The model must already be downloaded locally.

## Commands

```bash
freeda detect       # list installed backends
freeda config       # show effective configuration
freeda power up     # start the configured backend
freeda status       # inspect endpoint, listener PID, and /v1/models health
freeda power down   # stop the backend
freeda wake         # start the backend if needed, then launch freeda.py
freeda wake -d      # same, but stream the app's diagnostics to the terminal
freeda wake terminal [dir]  # Freeda Terminal: your shell with Freeda built in (opens here)
freeda agent        # start the backend if needed, then launch agent.py
freeda radio kiss   # open the radio mini player on Kiss 100 (no backend needed)
freeda radio kiss tv # play Kiss 100 on the Android TV instead
freeda radio --full # open the expanded window with the saved stations
freeda radio off    # close the radio player
freeda music        # open the standalone music player (no backend needed)
freeda music mini   # open the compact music bar
freeda music off    # close the music player
freeda music "lofi beats" tv  # search and play music on the Android TV
freeda video        # open the standalone video player (no backend needed)
freeda video "lofi" # open it with a search (or pass a video URL)
freeda video mini   # open the compact video bar
freeda video off    # close the video player
freeda video "big buck bunny" tv  # search and play video on the Android TV
freeda tv status    # is the TV reachable and is Freeda installed?
freeda tv install   # install/update the Freeda TV app over adb
freeda tv stop      # close the TV overlay
freeda movie        # open the movie player with built-in search (no backend needed)
freeda movie "the dark knight"  # search a movie or show and play it
freeda movie "silicon valley"   # finds the series when the movie namesake has no source
freeda movie "dune" --list      # list the search results and exit
freeda movie "dune" --pick 2    # play the second search result
freeda movie off    # close the movie/video player
```

`freeda wake` leaves the backend running after the desktop app exits. Use `freeda power down` to stop it.

`freeda radio` opens the radio mini player from `radio_player.py`, streaming a
station; it needs neither the backend nor a model, so it works before
`freeda power up`. `freeda radio <station>` opens (or switches) the mini player
to that station, and the player's prev/next buttons walk the saved stations.
`freeda radio --full` opens the expanded window listing them, `freeda radio
list` prints them, and `freeda radio off` closes the player. The station table
still comes from `freeda-tv/radio_local.py`. Because the player needs
`pywebview`, the command launches it with the project `.venv` interpreter rather
than the CLI's own environment.

`freeda music` opens the standalone player from `music_player.py` (the music
half of `media_player.py`, split out so it can run on its own). `freeda music`
opens the full window, `freeda music mini` opens the compact bar, and
`freeda music off` closes it. It also needs neither the backend nor a model.
Because the player needs `pywebview` and `yt-dlp`, the command launches it with
the project `.venv` interpreter rather than the CLI's own environment.

`freeda video` opens the standalone video player from `video_player.py` (the
video half of `media_player.py`, split out the same way). It opens the full
window, `freeda video mini` opens the compact bar, and `freeda video off` closes
it. A URL or search may follow the command, e.g. `freeda video https://youtu.be/...`
or `freeda video "lofi beats"`, and is loaded on open. The player's quality menu
lists every resolution the video offers; high ones (1080p and up) are usually
video-only and play with a paired audio track. Press F (or the full screen
button in the controls) for full screen; the compact bar keeps the video playing
inside its thumbnail. It also needs neither the backend nor a model, and is
launched with the project `.venv` interpreter.

`freeda tv` drives the Freeda TV app on Android TV. Add a trailing `tv` to any
player command to send it to the TV instead of this Mac:
`freeda radio kiss tv`, `freeda music "lofi beats" tv`, and
`freeda video "big buck bunny" tv`. Radio reuses the station table;
music/video search with yt-dlp in the project `.venv` and resolve a stream
(Android TV gets a muxed video rendition when one exists). The command wakes the
TV over adb and sends a `freedaradio://`, `freedamusic://`, or `freedavideo://`
deep link to the app's transparent overlay. `freeda tv status` checks the
connection and install, `freeda tv install` installs the release APK, and
`freeda tv stop` closes the overlay. The connection tries `192.168.1.5:5555`
then the mDNS name `Android.local:5555`; set `FREEDA_TV_ADDRESS` to override.

`freeda movie` opens the movie player: the same video player, in a movie mode
with a catalogue search built in. With no title it opens straight to search, so
you can browse posters and click one to play; the search box stays available
from the header button after playback starts. With a title it searches Reelix's
TMDB-backed catalogue and opens that title directly. The catalogue covers both
films and TV series (results are labelled), so `freeda movie "silicon valley"`
finds the 2014 series when the 2013 movie namesake has no source. The search runs
against Reelix and the stream comes from VidBolt or Vidy (the provider is probed
before it is used; series prefer Vidy, whose H.264 stream plays in WebKit where
VidBolt's HEVC renditions stall). The provider page is what the player opens, so
it still shows the title and poster. If a title has no source anywhere, the CLI
says so and suggests `--list`/`--pick`, and the player reopens the catalogue with
the reason instead of leaving a blank window. `freeda movie "the dark knight"`
picks the top match, `--pick N` selects another, `--list` prints the results, and
`--url` prints the resolved stream URL without opening the player. A trailing
year is understood too, so `freeda movie "superman 2025"` finds the right film.
`freeda movie off` closes the player (the same player `freeda video` uses). It
also needs neither the backend nor a model, and is launched with the project
`.venv` interpreter.

## Logs

The desktop app prints a lot of `[tag] ...` diagnostics. `freeda wake` captures
them to a per-run log under `~/.freeda/logs/wake-<timestamp>.log`, so the
terminal shows only the CLI's own progress. The newest 20 runs are kept.

Pass `--debug-mode` (`-d`) to also stream the diagnostics live. Each process is
grouped under a banner, so lines from different processes never blur together:

```text
┌── debug ── freeda.py (orb) · pid 4711 ───────────────────────
│ [tools] config freeda_tools.json · chat:12, plan:21, work:*, code:0
│ [layout] orb     x=536 y=131 w=440 h=700
│ [jira] JQL: assignee = currentUser() AND statusCategory = 'In Progress'
└── end freeda.py (orb) · pid 4711 ────────────────────────────
```

If the app exits with an error, its last lines are replayed (demarcated the same
way) even without `--debug-mode`, so a failure is visible without the noise.

## Code layout

- `freeda_cli.py` builds the parser and dispatches commands.
- `freeda_cli_config.py` reads configuration and saves backend run state.
- `freeda_cli_utils.py` contains shared process, port, and URL helpers.
- `freeda_cli_backends.py` detects and starts MLX, llama.cpp, Ollama, and LM Studio.
- `freeda_cli_power.py`, `freeda_cli_status.py`, and `freeda_cli_wake.py` implement the user-facing commands.
- `freeda_cli_radio.py` opens the radio mini player from `radio_player.py` (`freeda radio`).
- `freeda_cli_music.py` opens the standalone music player from `music_player.py` (`freeda music`).
- `freeda_cli_video.py` opens the standalone video player from `video_player.py` (`freeda video`).
- `freeda_cli_tv.py` sends radio/music/video deep links to the Freeda TV app over adb (`freeda tv`, and the trailing `tv` on the player commands).
- `freeda_cli_movie.py` searches Reelix for movies and series, resolves a VidBolt/Vidy stream (via the shared `movie_providers.py`), and plays it via `freeda video`'s player (`freeda movie`).
- `freeda_cli_opencode.py` manages the `opencode serve` instance Freeda starts for the Projects tab and code mode.
- `freeda_cli_logs.py` captures each process's output per run and renders the `--debug-mode` banners.
- `freeda_cli_agent.py` launches the terminal PyClaw agent using the configured backend.
- `pyproject.toml` declares the console command and installs the CLI modules.

## Troubleshooting

- **`No module named freeda_cli` (or `freeda_cli_<name>`, right after a new module was added):** the editable install's module map is stale. Reinstall with `python -m pip install --no-build-isolation -e ./freeda-cli`, then run `hash -r` and check that `which freeda` points inside `.venv/bin/`. The `freeda_cli_src.pth` from the Install section prevents a repeat.
- **`freeda` runs old code, or a subcommand documented here is missing:** a pipx copy install holds its own snapshot of the modules, so repo edits and new `freeda_cli_*.py` files are invisible to it. Run `which freeda`; if it points at `~/.local/bin/freeda`, `pipx reinstall freeda-cli` (or copy the changed modules into its `site-packages`) after pulling or editing `freeda-cli/`.
- **`No module named pyttsx3` (or another app dependency):** `freeda wake` starts `freeda.py` with the Python interpreter that runs the `freeda` executable. Install the app dependencies in `.venv` and ensure the `.venv/bin/freeda` command is selected.
- **Qwen3.5 is unsupported:** upgrade `mlx-openai-server` and `mlx-lm` in the project's Python 3.12 environment.
- **Port is already in use:** inspect it with `lsof -nP -iTCP:8000 -sTCP:LISTEN`. `freeda status` checks the configured port and model endpoint even if no CLI state file exists. `freeda power down` stops a matching backend process and leaves unrelated listeners alone.
- **Startup error is hidden:** run the printed `mlx-openai-server launch ...` command directly in a terminal to see the server's diagnostic output.
- **App diagnostics are quiet or noisy:** `freeda wake` writes them to `~/.freeda/logs/wake-<timestamp>.log` (the newest file is always the current run). Use `freeda wake --debug-mode` to stream them live, or `tail -f` that file.
