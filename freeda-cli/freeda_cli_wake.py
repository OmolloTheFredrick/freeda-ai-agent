"""Launch the Freeda desktop app after ensuring its backend is running.

Child processes (the orb, and the fallback backend when it is used) print a lot
of diagnostics. Those go to a per-run log file so the terminal stays clean;
`freeda wake --debug-mode` also streams them live, grouped per process.
"""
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
from freeda_cli_logs import WakeLog, pump, short_path

# Words typed at the wake prompt that close the orb, like Ctrl+C.
_EXIT_WORDS = {"exit", "quit"}

# Labels that name each process in the log and the debug banners.
_ORB = "freeda.py (orb)"
_BACKEND = "backend (mlx-vlm)"

# One-line description of each `wake` window mode, for the log.
_MODE_NOTES = {
    "mini": "launcher orb only (the big orb and desktop widgets are skipped)",
    "full": "both orbs (launcher + big); the desktop widgets are skipped",
    "dashboard": "dashboard: both orbs + clock/system/Jira/news/recent/workspace",
}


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


def _start_mlx_vlm_server(host: str, port: int, model: str | None, log: WakeLog) -> int:
    """Fallback starter: run mlx_vlm.server as an OpenAI-compatible backend.

    mlx-openai-server fails on non-standard MLX packs (e.g. ternary weight
    formats) because its loader doesn't understand custom model types.
    mlx_vlm.server uses mlx-vlm's loader, which handles those packs.

    Returns the process return code. 0 means it started and the port is up.
    """
    if not model:
        log.err("✗ mlx-vlm fallback needs a model path; set model in freeda.config.json")
        return 1

    cmd = [
        sys.executable, "-u", "-m", "mlx_vlm.server",
        "--model", str(model),
        "--port", str(port),
        "--host", host,
    ]
    log.note(f"  fallback: {' '.join(cmd)}")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        log.err(f"✗ could not spawn mlx_vlm.server: {exc}")
        return 1

    log.open_process(_BACKEND, proc.pid)
    log.note("  waiting for the model to load (this can take a few minutes)...")

    # A reader thread keeps draining stdout for the whole process lifetime, so
    # the server can never block on a full pipe once the "ready" line is seen.
    ready = threading.Event()

    def _read() -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            text = raw.rstrip("\r\n")
            log.line(_BACKEND, text)
            if "Uvicorn running" in text or "Application startup complete" in text:
                ready.set()

    threading.Thread(target=_read, daemon=True).start()

    deadline = time.monotonic() + 300  # 5 minutes; ternary packs are slow to load
    while time.monotonic() < deadline:
        if ready.wait(timeout=0.5) or proc.poll() is not None:
            break

    if not ready.is_set():
        # Either the process exited or the deadline hit.
        if proc.poll() is None:
            log.note("✗ mlx_vlm.server did not come up in time")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        log.err("✗ mlx_vlm.server did not come up")
        log.close_process(_BACKEND, proc.pid)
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
            log.note(f"  ✓ mlx_vlm.server listening on {format_host_port(host, port)} (pid {proc.pid})")
            log.close_process(_BACKEND, proc.pid)
            return 0
        time.sleep(0.5)

    log.err(f"✗ mlx_vlm.server started but {format_host_port(host, port)} is not listening")
    proc.terminate()
    log.close_process(_BACKEND, proc.pid)
    return 1


def cmd_wake(args: argparse.Namespace) -> int:
    """Bring Freeda up: start a backend if needed, then launch the orb.

    Freeda's OpenCode server is started too if it is not already up. Both are
    left running after the orb closes; only `freeda power down` stops them.

    The orb and the fallback backend print diagnostics; those are captured to a
    per-run log file. `--debug-mode` streams them live, one process at a time.
    """
    log = WakeLog(debug=getattr(args, "debug_mode", False))
    log.note("⚡ Freeda wake")
    log.note("─" * 40)

    # 1. Ensure a backend is running.
    cfg = load_config()
    state = _backend_already_running()
    if state:
        log.note(f"✓ Backend already running: {state.get('backend')} "
                 f"@ {format_host_port(state['host'], int(state['port']))}")
        host = state["host"]
        port = int(state["port"])
        model = state.get("model")
    else:
        log.note("→ No backend running. Starting one…")
        if args.backend:
            cfg["backend"] = args.backend
        if args.port is not None:
            cfg["port"] = args.port
        if args.model:
            cfg["model"] = args.model

        err = config_error(cfg)
        if err:
            log.err(f"✗ {err}")
            return 2

        backend = resolve_backend(cfg)
        if not backend:
            log.err("✗ No inference backend installed. Install one of: "
                    "mlx-openai-server, mlx-vlm, llama.cpp, ollama, LM Studio")
            return 1

        host = cfg.get("host", "127.0.0.1")
        port = int(cfg.get("port") or BACKEND_DEFAULT_PORTS[backend])
        model = cfg.get("model")

        rc = STARTERS[backend](cfg)
        if rc != 0 and backend == "mlx":
            # mlx-openai-server failed. Try mlx-vlm's server, which handles
            # custom MLX model types (ternary packs, etc.) that the standard
            # loader rejects.
            log.note("→ mlx-openai-server failed; trying mlx-vlm fallback…")
            rc = _start_mlx_vlm_server(host, port, model, log)

        if rc != 0:
            log.note(f"  log: {short_path(log.path)}")
            log.close()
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
    log.note(f"  endpoint: {base_url}")
    if model:
        log.note(f"  model:    {model}")

    # 3. Make sure Freeda's OpenCode server is up, and point the orb at it so
    #    the Projects tab and code mode use the server power down will stop.
    env.update(opencode_server.ensure(cfg))

    # In debug mode, let the orb's own FREEDA_DEBUG paths light up too.
    if log.debug:
        env["FREEDA_DEBUG"] = "1"

    # 4. Locate and launch freeda.py.
    entry = args.app or _find_freeda_entry()
    if not entry or not Path(entry).is_file():
        log.err("✗ Could not find freeda.py. Pass --app /path/to/freeda.py.")
        log.err("  Or set FREEDA_APP_PATH env var.")
        log.close()
        return 1

    log.note(f"→ Launching {entry}…")
    # `freeda wake mini|full|dashboard` (bare word) or the matching flag picks
    # which windows freeda.py opens; plain `freeda wake` is the big orb alone.
    app_args = list(args.app_args)
    mode = None
    for name in ("dashboard", "full", "mini"):
        if getattr(args, name, False) or app_args[:1] == [name]:
            mode = name
            break
    if mode and app_args[:1] == [mode]:
        app_args = app_args[1:]
    if mode:
        app_args = [f"--{mode}", *app_args]
        log.note(f"  mode: {_MODE_NOTES[mode]}")

    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(entry), *app_args],
            env=env,
            cwd=Path(entry).resolve().parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        log.err(f"✗ Failed to launch freeda.py: {exc}")
        log.close()
        return 1

    # The orb's diagnostics go to the log file; the terminal shows them only
    # in debug mode, under a banner that names the process.
    log.note(f"  log: {short_path(log.path)}"
             + ("" if log.debug else "   (--debug-mode streams it live)"))
    log.open_process(_ORB, proc.pid)
    reader = threading.Thread(target=pump, args=(proc.stdout, log, _ORB), daemon=True)
    reader.start()

    # Record the orb PID so `freeda exit` (from this or another terminal) can
    # find and close it later. Backend bookkeeping in the state file is kept.
    update_state(app_pid=proc.pid)

    # Typing `exit` (or `quit`) at the prompt closes the orb, mirroring Ctrl+C.
    # Only watched on an interactive terminal so piped/scripted runs are unaffected.
    def _watch_stdin() -> None:
        try:
            for line in sys.stdin:
                if line.strip().lower() in _EXIT_WORDS:
                    log.note("\n-> exit; closing Freeda…")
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
        log.note("\n→ Interrupted; closing orb…")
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

    # Let the reader drain the orb's remaining lines, then close its banner
    # before the CLI prints its own summary.
    reader.join(timeout=2)
    log.close_process(_ORB, proc.pid)
    log.note(f"✓ Freeda exited (code {rc})")
    if rc not in (0, 130) and log.has_output:
        log.err(f"✗ Freeda exited with code {rc}; captured output:")
        log.err(f"  full log: {short_path(log.path)}")
        log.tail_block(_ORB, proc.pid)
    log.note(f"→ Backend left running at {base_url}.")
    log.note("  Stop it with: freeda power down")
    log.close()

    return rc if rc >= 0 else 1
