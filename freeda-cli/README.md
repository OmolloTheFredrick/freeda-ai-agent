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
freeda agent        # start the backend if needed, then launch agent.py
```

`freeda wake` leaves the backend running after the desktop app exits. Use `freeda power down` to stop it.

## Code layout

- `freeda_cli.py` builds the parser and dispatches commands.
- `freeda_cli_config.py` reads configuration and saves backend run state.
- `freeda_cli_utils.py` contains shared process, port, and URL helpers.
- `freeda_cli_backends.py` detects and starts MLX, llama.cpp, Ollama, and LM Studio.
- `freeda_cli_power.py`, `freeda_cli_status.py`, and `freeda_cli_wake.py` implement the user-facing commands.
- `freeda_cli_agent.py` launches the terminal PyClaw agent using the configured backend.
- `pyproject.toml` declares the console command and installs the CLI modules.

## Troubleshooting

- **`No module named freeda_cli`:** reinstall with `python -m pip install --no-build-isolation -e ./freeda-cli`, then run `hash -r` and check that `which freeda` points inside `.venv/bin/`.
- **`No module named pyttsx3` (or another app dependency):** `freeda wake` starts `freeda.py` with the Python interpreter that runs the `freeda` executable. Install the app dependencies in `.venv` and ensure the `.venv/bin/freeda` command is selected.
- **Qwen3.5 is unsupported:** upgrade `mlx-openai-server` and `mlx-lm` in the project's Python 3.12 environment.
- **Port is already in use:** inspect it with `lsof -nP -iTCP:8000 -sTCP:LISTEN`. `freeda status` checks the configured port and model endpoint even if no CLI state file exists. `freeda power down` stops a matching backend process and leaves unrelated listeners alone.
- **Startup error is hidden:** run the printed `mlx-openai-server launch ...` command directly in a terminal to see the server's diagnostic output.
