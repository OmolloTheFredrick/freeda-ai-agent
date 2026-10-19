"""Launch the Freeda desktop app after ensuring its backend is running."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from freeda_cli_backends import STARTERS, resolve_backend
from freeda_cli_config import (
    BACKEND_DEFAULT_PORTS, config_error, load_config, load_state,
)
from freeda_cli_utils import format_host_port, pid_alive, port_listening, server_url

def _find_freeda_entry() -> Path | None:
    """Locate freeda.py — the orb's entry point."""
    candidates = [
        Path.cwd() / "freeda.py",
        Path(__file__).resolve().parent / "freeda.py",
    ]
    env_path = os.environ.get("FREEDA_APP_PATH")
    if env_path:
        candidates.append(Path(env_path))
    for c in candidates:
        if c.is_file():
            return c
    return None

def _backend_already_running() -> dict | None:
    """Return run.json state if a live backend is confirmed, else None."""
    state = load_state()
    if not state:
        return None
    host = state.get("host", "127.0.0.1")
    port = int(state.get("port") or 0)
    pid = state.get("pid")
    if not port or not port_listening(port, host):
        return None
    if pid and not pid_alive(int(pid)):
        # Port is live but the recorded process is gone — probably a different server.
        return None
    return state

def cmd_wake(args: argparse.Namespace) -> int:
    """Bring Freeda up: start a backend if needed, then launch the orb.

    The backend is always left running after the orb closes. Only
    `freeda power down` stops it.
    """
    print("⚡ Freeda wake")
    print("─" * 40)

    # 1. Ensure a backend is running.
    state = _backend_already_running()
    if state:
        print(f"✓ Backend already running: {state.get('backend')} "
              f"@ {format_host_port(state['host'], int(state['port']))}")
        host = state["host"]
        port = int(state["port"])
        model = state.get("model")
    else:
        print("→ No backend running. Starting one…")
        cfg = load_config()
        if args.backend:
            cfg["backend"] = args.backend
        if args.port is not None:
            cfg["port"] = args.port
        if args.model:
            cfg["model"] = args.model

        err = config_error(cfg)
        if err:
            print(f"✗ {err}", file=sys.stderr)
            return 2

        backend = resolve_backend(cfg)
        if not backend:
            print("✗ No inference backend installed. Install one of: "
                  "mlx-openai-server, llama.cpp, ollama, LM Studio", file=sys.stderr)
            return 1

        rc = STARTERS[backend](cfg)
        if rc != 0:
            return rc

        state = load_state() or {}
        host = state.get("host", cfg.get("host", "127.0.0.1"))
        port = int(state.get("port") or cfg.get("port") or BACKEND_DEFAULT_PORTS[backend])
        model = state.get("model") or cfg.get("model")

    # 2. Prepare env for the orb.
    base_url = server_url(host, port)
    env = os.environ.copy()
    env["FREEDA_LOCAL_BASE_URL"] = base_url
    if model:
        env["FREEDA_LOCAL_MODEL"] = str(model)
    print(f"  endpoint: {base_url}")
    if model:
        print(f"  model:    {model}")

    # 3. Locate and launch freeda.py.
    entry = args.app or _find_freeda_entry()
    if not entry or not Path(entry).is_file():
        print("✗ Could not find freeda.py. Pass --app /path/to/freeda.py.", file=sys.stderr)
        print("  Or set FREEDA_APP_PATH env var.", file=sys.stderr)
        return 1

    print(f"→ Launching {entry}…")
    try:
        proc = subprocess.Popen(
            [sys.executable, str(entry), *args.app_args],
            env=env,
            cwd=Path(entry).resolve().parent,
        )
    except OSError as exc:
        print(f"✗ Failed to launch freeda.py: {exc}", file=sys.stderr)
        return 1

    # 4. Wait for the orb to close.
    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        print("\n→ Interrupted; closing orb…")
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rc = 130

    print(f"✓ Freeda exited (code {rc})")
    print(f"→ Backend left running at {base_url}.")
    print("  Stop it with: freeda power down")

    return rc if rc >= 0 else 1
