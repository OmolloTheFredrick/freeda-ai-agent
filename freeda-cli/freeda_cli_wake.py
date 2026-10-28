"""Launch the Freeda desktop app after ensuring its backend is running."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from freeda_cli_backends import STARTERS, resolve_backend
from freeda_cli_config import (
    BACKEND_DEFAULT_PORTS, config_error, load_config, load_state, update_state,
)
from freeda_cli_utils import format_host_port, pid_alive, port_listening, server_url
import freeda_cli_opencode as opencode_server

# Words typed at the wake prompt that close the orb, like Ctrl+C.
_EXIT_WORDS = {"exit", "quit"}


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


def _start_mlx_vlm_server(host: str, port: int, model: str | None) -> int:
    """Fallback starter: run mlx_vlm.server as an OpenAI-compatible backend.

    mlx-openai-server fails on non-standard MLX packs (e.g. ternary weight
    formats) because its loader doesn't understand custom model types.
    mlx_vlm.server uses mlx-vlm's loader, which handles those packs.

    Returns the process return code. 0 means it started and the port is up.
    """
    if not model:
        print("✗ mlx-vlm fallback needs a model path; set model in freeda.config.json",
              file=sys.stderr)
        return 1

    cmd = [
        sys.executable, "-m", "mlx_vlm.server",
        "--model", str(model),
        "--port", str(port),
        "--host", host,
    ]
    print(f"  fallback: {' '.join(cmd)}")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        print(f"✗ could not spawn mlx_vlm.server: {exc}", file=sys.stderr)
        return 1

    # Watch stdout for the "Uvicorn running" line, and the port for liveness.
    deadline = time.monotonic() + 300  # 5 minutes; ternary packs are slow to load
    started = False
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            print(f"  {line.rstrip()}")
            if "Uvicorn running" in line or "Application startup complete" in line:
                started = True
                break
            if time.monotonic() > deadline:
                break
    except Exception as exc:  # noqa: BLE001
        print(f"✗ reading mlx_vlm.server output failed: {exc}", file=sys.stderr)

    if not started:
        # Either the read loop ended (process exited) or the deadline hit.
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        print("✗ mlx_vlm.server did not come up", file=sys.stderr)
        return 1

    # The server prints the Uvicorn line before the port is actually accepting
    # connections. Wait for it.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if port_listening(port, host):
            # Record state so power down can stop it.
            from freeda_cli_config import save_state
            save_state({
                "backend": "mlx",
                "host": host,
                "port": port,
                "model": str(model),
                "pid": proc.pid,
                "started_by": "mlx-vlm-fallback",
            })
            print(f"  ✓ mlx_vlm.server listening on {format_host_port(host, port)} (pid {proc.pid})")
            return 0
        time.sleep(0.5)

    print(f"✗ mlx_vlm.server started but {format_host_port(host, port)} is not listening",
          file=sys.stderr)
    proc.terminate()
    return 1


def cmd_wake(args: argparse.Namespace) -> int:
    """Bring Freeda up: start a backend if needed, then launch the orb.

    Freeda's OpenCode server is started too if it is not already up. Both are
    left running after the orb closes; only `freeda power down` stops them.
    """
    print("⚡ Freeda wake")
    print("─" * 40)

    # 1. Ensure a backend is running.
    cfg = load_config()
    state = _backend_already_running()
    if state:
        print(f"✓ Backend already running: {state.get('backend')} "
              f"@ {format_host_port(state['host'], int(state['port']))}")
        host = state["host"]
        port = int(state["port"])
        model = state.get("model")
    else:
        print("→ No backend running. Starting one…")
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
                  "mlx-openai-server, mlx-vlm, llama.cpp, ollama, LM Studio", file=sys.stderr)
            return 1

        host = cfg.get("host", "127.0.0.1")
        port = int(cfg.get("port") or BACKEND_DEFAULT_PORTS[backend])
        model = cfg.get("model")

        rc = STARTERS[backend](cfg)
        if rc != 0 and backend == "mlx":
            # mlx-openai-server failed. Try mlx-vlm's server, which handles
            # custom MLX model types (ternary packs, etc.) that the standard
            # loader rejects.
            print("→ mlx-openai-server failed; trying mlx-vlm fallback…")
            rc = _start_mlx_vlm_server(host, port, model)

        if rc != 0:
            return rc

        state = load_state() or {}
        host = state.get("host", host)
        port = int(state.get("port") or port)
        model = state.get("model") or model

    # 2. Prepare env for the orb.
    base_url = server_url(host, port)
    env = os.environ.copy()
    env["FREEDA_LOCAL_BASE_URL"] = base_url
    if model:
        env["FREEDA_LOCAL_MODEL"] = str(model)
    print(f"  endpoint: {base_url}")
    if model:
        print(f"  model:    {model}")

    # 3. Make sure Freeda's OpenCode server is up, and point the orb at it so
    #    the Projects tab and code mode use the server power down will stop.
    env.update(opencode_server.ensure(cfg))

    # 4. Locate and launch freeda.py.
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

    # Record the orb PID so `freeda exit` (from this or another terminal) can
    # find and close it later. Backend bookkeeping in the state file is kept.
    update_state(app_pid=proc.pid)

    # Typing `exit` (or `quit`) at the prompt closes the orb, mirroring Ctrl+C.
    # Only watched on an interactive terminal so piped/scripted runs are unaffected.
    def _watch_stdin() -> None:
        try:
            for line in sys.stdin:
                if line.strip().lower() in _EXIT_WORDS:
                    print("\n-> exit; closing Freeda...")
                    try:
                        proc.terminate()
                    except Exception:  # noqa: BLE001
                        pass
                    return
        except Exception:  # noqa: BLE001
            pass

    if sys.stdin is not None and sys.stdin.isatty():
        threading.Thread(target=_watch_stdin, daemon=True).start()

    # 5. Wait for the orb to close.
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
    finally:
        # Drop our orb's PID, but only if a newer one (e.g. from `freeda
        # refresh`) has not already replaced it. Keeps backend state intact.
        current = load_state() or {}
        if current.get("app_pid") == proc.pid:
            update_state(app_pid=None)

    print(f"✓ Freeda exited (code {rc})")
    print(f"→ Backend left running at {base_url}.")
    print("  Stop it with: freeda power down")

    return rc if rc >= 0 else 1