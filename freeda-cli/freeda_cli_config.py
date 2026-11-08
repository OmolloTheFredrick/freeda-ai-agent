"""Configuration and persisted run-state helpers for the Freeda CLI."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SUPPORTED_BACKENDS = ("mlx", "llamacpp", "ollama", "lmstudio")

CONFIG_PATHS = [
    Path.cwd() / "freeda.config.json",
    Path.home() / ".freeda" / "config.json",
]

STATE_PATH = Path.home() / ".freeda" / "run.json"

# The OpenCode server Freeda starts (`opencode serve`). Kept in its own file so
# the backend's run-state bookkeeping never clobbers its PID or password.
OPENCODE_STATE_PATH = Path.home() / ".freeda" / "opencode.json"

# The local radio player (`freeda radio`). Its own file for the same reason: the
# station and the player's PID are unrelated to the backend's bookkeeping.
RADIO_STATE_PATH = Path.home() / ".freeda" / "radio.json"

# The standalone music player (`freeda music`). Its own file too, so its PID and
# full/mini mode never touch backend, OpenCode, or radio bookkeeping.
MUSIC_STATE_PATH = Path.home() / ".freeda" / "music.json"

# The standalone video player (`freeda video`). Kept separate for the same
# reason: its PID, mode, and last-opened target are its own bookkeeping.
VIDEO_STATE_PATH = Path.home() / ".freeda" / "video.json"

# The movie player (`freeda movie`). Its own file so it can run alongside the
# video player: opening a film never closes the video, and `movie off` only
# reaches the movie window.
MOVIE_STATE_PATH = Path.home() / ".freeda" / "movie.json"

# The full desktop workspace (`freeda wake workspace`). Its own file so its PID
# never touches the orb, backend, or any of the media players.
WORKSPACE_STATE_PATH = Path.home() / ".freeda" / "workspace.json"

# OpenCode's API server: `freeda power up` starts it, `freeda power down` stops
# it, and the orb's Projects tab talks to it.
OPENCODE_DEFAULT_HOST = "127.0.0.1"
OPENCODE_DEFAULT_PORT = 4096

DEFAULT_CONFIG: dict = {
    "backend": "auto",
    "port": None,
    "model": None,
    "host": "127.0.0.1",
    "opencode": True,
    "opencode_port": OPENCODE_DEFAULT_PORT,
    "opencode_host": None,
    # Per-brain provider/model chains (base, think, code). Kept in the config
    # file for visibility, but the effective block is read by brains.py so the
    # per-machine chains in ~/.freeda/config.json always apply. See
    # `freeda brain`.
    "brains": {},
}

BACKEND_DEFAULT_PORTS = {
    "mlx": 8000,
    "llamacpp": 8080,
    "ollama": 11434,
    "lmstudio": 1234,
}

BACKEND_PRIORITY = ["mlx", "llamacpp", "ollama", "lmstudio"]

BACKEND_ALIASES = {
    "mlx-openai-server": "mlx",
    "llama.cpp": "llamacpp",
    "llama_cpp": "llamacpp",
    "lm-studio": "lmstudio",
    "lm_studio": "lmstudio",
}

def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    for path in CONFIG_PATHS:
        if path.exists():
            try:
                data = json.loads(path.read_text())
                if not isinstance(data, dict):
                    raise ValueError("config root must be a JSON object")
                cfg.update({k: v for k, v in data.items() if v is not None})
                cfg["_source"] = str(path)
                break
            except Exception as exc:
                print(f"⚠ Failed to read {path}: {exc}", file=sys.stderr)
    for env_key, cfg_key in [
        ("FREEDA_BACKEND", "backend"),
        ("FREEDA_PORT", "port"),
        ("FREEDA_MODEL", "model"),
        ("FREEDA_HOST", "host"),
        ("FREEDA_OPENCODE_PORT", "opencode_port"),
        ("FREEDA_OPENCODE_HOST", "opencode_host"),
    ]:
        if os.environ.get(env_key):
            cfg[cfg_key] = os.environ[env_key]
    if os.environ.get("FREEDA_OPENCODE"):
        cfg["opencode"] = as_bool(os.environ["FREEDA_OPENCODE"])
    cfg["opencode"] = as_bool(cfg.get("opencode"), True)
    if isinstance(cfg.get("backend"), str):
        backend = cfg["backend"].strip().lower()
        cfg["backend"] = BACKEND_ALIASES.get(backend, backend)
    return cfg

def as_bool(value, default: bool = True) -> bool:
    """Interpret config/env values like ``false``, ``0`` or ``off`` as False."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"", "0", "false", "no", "off"}

def config_error(cfg: dict) -> str | None:
    backend = cfg.get("backend")
    if not isinstance(backend, str) or backend not in {"auto", *SUPPORTED_BACKENDS}:
        return f"Unsupported backend: {backend!r}. Choose one of: auto, {', '.join(SUPPORTED_BACKENDS)}."
    host = cfg.get("host")
    if not isinstance(host, str) or not host.strip():
        return "The configured host must be a non-empty hostname or IP address."
    cfg["host"] = host.strip()
    port = cfg.get("port")
    if port is not None:
        try:
            port = int(port)
        except (TypeError, ValueError):
            return f"Invalid port: {cfg['port']!r}. Use an integer from 1 to 65535."
        if not 1 <= port <= 65535:
            return f"Invalid port: {port}. Use an integer from 1 to 65535."
        cfg["port"] = port
    if cfg.get("opencode", True):
        error = _opencode_error(cfg)
        if error:
            return error
    return None

def _opencode_error(cfg: dict) -> str | None:
    """Validate the OpenCode server settings (only when it is enabled)."""
    port = cfg.get("opencode_port")
    if port is not None:
        try:
            port = int(port)
        except (TypeError, ValueError):
            return f"Invalid opencode_port: {cfg['opencode_port']!r}. Use an integer from 1 to 65535."
        if not 1 <= port <= 65535:
            return f"Invalid opencode_port: {port}. Use an integer from 1 to 65535."
        cfg["opencode_port"] = port
    host = cfg.get("opencode_host")
    if host is not None:
        if not isinstance(host, str) or not host.strip():
            return "The configured opencode_host must be a non-empty hostname or IP address."
        cfg["opencode_host"] = host.strip()
    return None

def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2))

def load_state() -> dict | None:
    if not STATE_PATH.exists():
        return None
    try:
        return json.loads(STATE_PATH.read_text())
    except Exception as exc:
        print(f"⚠ Could not read state file {STATE_PATH}: {exc}", file=sys.stderr)
        return None

def update_state(**changes) -> dict:
    """Merge ``changes`` into the persisted run-state and return the result.

    Unlike :func:`save_state`, this preserves fields written by other commands
    (e.g. the backend ``pid`` recorded by ``freeda power up``) so recording the
    orb's ``app_pid`` never clobbers backend bookkeeping.
    """
    state = load_state() or {}
    state.update(changes)
    save_state(state)
    return state

def clear_state() -> None:
    try:
        STATE_PATH.unlink()
    except FileNotFoundError:
        pass
