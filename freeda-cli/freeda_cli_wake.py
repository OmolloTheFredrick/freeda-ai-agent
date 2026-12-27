"""Launch the Freeda desktop app (or the terminal agent) after ensuring its
backend is running.

Variants (default: the big orb)::

    freeda wake               big orb, alone
    freeda wake mini|full|dashboard
    freeda wake workspace     the full workspace window
    freeda wake terminal [dir]  Freeda Terminal: a real shell with Freeda built in
    freeda wake agent         the terminal agent (takes over this terminal)

Unless ``--debug-mode`` is given, a variant is launched detached: the command
returns to the shell promptly and the app keeps running in the background (its
output still goes to the per-run log file). ``--debug-mode`` stays attached and
streams those diagnostics live, grouped per process, including the workspace.
The ``agent`` variant always runs in the foreground because it owns the
terminal. ``terminal`` opens in the folder you ran the command from (or the
folder given after it).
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
from freeda_cli_utils import format_host_port, package_file, pid_alive, port_listening, server_url
import freeda_cli_opencode as opencode_server
from freeda_cli_logs import WakeLog, pump, short_path

# Words typed at the wake prompt that close the orb, like Ctrl+C.
_EXIT_WORDS = {"exit", "quit"}

# Labels that name each process in the log and the debug banners.
_ORB = "freeda.py (orb)"
_BACKEND = "backend (mlx-vlm)"

# A bare leading word selects a launch variant for `freeda wake <variant>`.
_VARIANT_WORDS = ("orb", "dashboard", "full", "mini", "workspace", "agent", "terminal")

# How long a detached GUI must stay up before we trust the launch.
_START_GRACE = 0.5

# One-line description of each `wake` window mode, for the log.
_MODE_NOTES = {
    "mini": "launcher orb only (the big orb and desktop widgets are skipped)",
    "full": "both orbs (launcher + big); the desktop widgets are skipped",
    "dashboard": "dashboard: both orbs + clock/system/Jira/news/recent/workspace",
}


def _find_freeda_entry() -> Path | None:
    """Locate freeda.py — the orb's entry point."""
    candidates = [
        package_file("freeda.py", "surfaces"),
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


def _normalize_debug(args: argparse.Namespace) -> bool:
    """Resolve ``--debug-mode`` whether argparse left it in ``app_args`` or not.

    The variant and its args are captured with ``argparse.REMAINDER``, so a flag
    written after the variant (``freeda wake workspace --debug-mode``) lands in
    ``app_args``. Honour it in either position and strip it before forwarding.
    """
    debug = bool(getattr(args, "debug_mode", False))
    app_args = list(getattr(args, "app_args", []) or [])
    for flag in ("--debug-mode", "-d"):
        while flag in app_args:
            app_args.remove(flag)
            debug = True
    args.app_args = app_args
    return debug


def cmd_wake(args: argparse.Namespace) -> int:
    """Bring Freeda up: start a backend if needed, then launch a variant.

    Freeda's OpenCode server is started too if it is not already up. Both are
    left running after the app closes; only `freeda power down` stops them.

    GUI variants launch detached so the command returns to the shell promptly;
    `--debug-mode` stays attached and streams their diagnostics live. The
    `agent` variant runs in the foreground because it owns the terminal.

    Because the variant and its args use ``argparse.REMAINDER``, ``--debug-mode``
    may arrive inside ``app_args`` (e.g. ``freeda wake workspace --debug-mode``);
    it is honoured in either position and stripped before the app sees it.
    """
    debug = _normalize_debug(args)

    log = WakeLog(debug=debug)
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

    # 4. Select the variant and launch it.
    variant, app_args = _select_variant(args)

    if variant == "workspace":
        # The workspace launcher detaches itself and records its own PID.
        os.environ.update(env)
        action = app_args[0] if app_args else "open"
        log.note("→ Opening the Freeda workspace..."
                 if action in ("", "open") else f"→ Freeda workspace: {action}...")
        rc = _wake_workspace(action, log)
        log.close()
        return rc
    if variant == "terminal":
        rc = _wake_terminal(app_args, env, log, args.app)
        log.close()
        return rc
    if variant == "agent":
        rc = _wake_agent(app_args, env, log, base_url)
        log.close()
        return rc

    entry = args.app or _find_freeda_entry()
    if not entry or not Path(entry).is_file():
        log.err("✗ Could not find freeda.py. Pass --app /path/to/freeda.py.")
        log.err("  Or set FREEDA_APP_PATH env var.")
        log.close()
        return 1

    launch_args = _app_args_for(variant, app_args)
    if variant in ("mini", "full", "dashboard"):
        log.note(f"  mode: {_MODE_NOTES[variant]}")

    if log.debug:
        rc = _launch_attached(entry, launch_args, env, log, base_url)
    else:
        rc = _launch_detached(entry, launch_args, env, log, base_url)
    log.close()
    return rc


# ---------------------------------------------------------------------------
# Variant selection and launchers
# ---------------------------------------------------------------------------
def _select_variant(args: argparse.Namespace) -> tuple[str, list[str]]:
    """Pick the launch variant and the args forwarded to it.

    The ``--mini`` / ``--full`` / ``--dashboard`` flags win; otherwise a bare
    leading word selects a variant. Anything left over is forwarded.
    """
    app_args = list(getattr(args, "app_args", []) or [])
    bare = app_args[0] if app_args and app_args[0] in _VARIANT_WORDS else None
    if bare:
        app_args = app_args[1:]
    for name in ("dashboard", "full", "mini"):
        if getattr(args, name, False):
            return name, app_args
    return (bare or "orb"), app_args


def _app_args_for(variant: str, forwarded: list[str]) -> list[str]:
    """Turn a GUI variant into freeda.py's window flags."""
    if variant in ("mini", "full", "dashboard"):
        return [f"--{variant}", *forwarded]
    return forwarded


def _launch_detached(entry: str, app_args: list[str], env: dict[str, str],
                     log: WakeLog, base_url: str) -> int:
    """Start the GUI in its own session and return to the shell promptly."""
    log.note(f"→ Launching {entry} in the background...")
    log.open_process(_ORB)
    try:
        sink = log.path.open("ab")
    except OSError as exc:
        log.err(f"✗ Could not open the run log for the app: {exc}")
        return 1
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(entry), *app_args],
            env=env,
            cwd=Path(entry).resolve().parent,
            stdin=subprocess.DEVNULL,
            stdout=sink,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    except OSError as exc:
        log.err(f"✗ Failed to launch freeda.py: {exc}")
        return 1
    finally:
        sink.close()

    # Catch a launch that dies immediately (missing dependency, bad interpreter)
    # without holding the shell for the app's whole lifetime.
    deadline = time.monotonic() + _START_GRACE
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log.err(f"✗ Freeda exited immediately (code {proc.returncode}).")
            log.err(f"  log: {short_path(log.path)}")
            return 1
        time.sleep(0.05)

    # Record the PID so `freeda exit` can close it from any terminal.
    update_state(app_pid=proc.pid)
    log.note(f"✓ Freeda is running in the background (pid {proc.pid})")
    log.note(f"  log: {short_path(log.path)}")
    log.note(f"  close: freeda exit   ·   backend: {base_url}")
    log.note("  (use --debug-mode to stay attached and stream logs)")
    return 0


def _launch_attached(entry: str, app_args: list[str], env: dict[str, str],
                     log: WakeLog, base_url: str) -> int:
    """Run the GUI attached, streaming its diagnostics (debug mode)."""
    log.note(f"→ Launching {entry}...")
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
        return 1

    # The app's diagnostics go to the log file; the terminal shows them only
    # in debug mode, under a banner that names the process.
    log.note(f"  log: {short_path(log.path)}")
    log.open_process(_ORB, proc.pid)
    reader = threading.Thread(target=pump, args=(proc.stdout, log, _ORB), daemon=True)
    reader.start()

    # Record the app PID so `freeda exit` (from this or another terminal) can
    # find and close it later. Backend bookkeeping in the state file is kept.
    update_state(app_pid=proc.pid)

    # Typing `exit` (or `quit`) at the prompt closes the app, mirroring Ctrl+C.
    # Only watched on an interactive terminal so piped/scripted runs are unaffected.
    def _watch_stdin() -> None:
        try:
            for line in sys.stdin:
                if line.strip().lower() in _EXIT_WORDS:
                    log.note("\n-> exit; closing Freeda...")
                    try:
                        proc.terminate()
                    except Exception:  # noqa: BLE001
                        pass
                    return
        except Exception:  # noqa: BLE001
            pass

    if sys.stdin is not None and sys.stdin.isatty():
        threading.Thread(target=_watch_stdin, daemon=True).start()

    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        log.note("\n→ Interrupted; closing orb...")
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rc = 130
    finally:
        # Drop our app's PID, but only if a newer one (e.g. from `freeda
        # refresh`) has not already replaced it. Keeps backend state intact.
        current = load_state() or {}
        if current.get("app_pid") == proc.pid:
            update_state(app_pid=None)

    # Let the reader drain the remaining lines, then close its banner before
    # the CLI prints its own summary.
    reader.join(timeout=2)
    log.close_process(_ORB, proc.pid)
    log.note(f"✓ Freeda exited (code {rc})")
    if rc not in (0, 130) and log.has_output:
        log.err(f"✗ Freeda exited with code {rc}; captured output:")
        log.err(f"  full log: {short_path(log.path)}")
        log.tail_block(_ORB, proc.pid)
    log.note(f"→ Backend left running at {base_url}.")
    log.note("  Stop it with: freeda power down")
    return rc if rc >= 0 else 1


def _wake_workspace(action: str, log: WakeLog) -> int:
    """Open (or manage) the workspace via its own launcher.

    ``freeda wake workspace [open|off|restart|status]`` forwards the action.
    Without debug mode the launcher detaches and records its own PID; with
    ``--debug-mode`` it runs attached and streams through ``log``.
    """
    from freeda_cli_workspace import cmd_workspace

    return cmd_workspace(argparse.Namespace(
        action=action, debug=log.debug, log=log,
    ))


def _find_terminal_entry(app: str | None) -> Path | None:
    """Locate terminal.py, which lives next to freeda.py."""
    candidates = []
    if os.environ.get("FREEDA_TERMINAL_PATH"):
        candidates.append(Path(os.environ["FREEDA_TERMINAL_PATH"]))
    orb = Path(app) if app else _find_freeda_entry()
    if orb:
        candidates.append(orb.resolve().parent / "terminal.py")
    candidates.append(Path(__file__).resolve().parent.parent / "terminal.py")
    return next((c for c in candidates if c.is_file()), None)


def _wake_terminal(app_args: list[str], env: dict[str, str], log: WakeLog,
                   app: str | None) -> int:
    """Open Freeda Terminal in the caller's folder (or the one given)."""
    entry = _find_terminal_entry(app)
    if not entry:
        log.err("✗ Could not find terminal.py. Set FREEDA_TERMINAL_PATH.")
        return 1
    folder = next((a for a in app_args if not a.startswith("-")), "") or os.getcwd()
    folder = str(Path(folder).expanduser().resolve())
    if not Path(folder).is_dir():
        log.err(f"✗ Not a folder: {folder}")
        return 1
    cmd = [sys.executable, "-u", str(entry), folder]
    log.note(f"→ Opening Freeda Terminal in {short_path(Path(folder))}...")
    if log.debug:
        env = {**env, "FREEDA_TERMINAL_DEBUG": "1"}
        try:
            return subprocess.call(cmd, env=env, cwd=entry.parent)
        except KeyboardInterrupt:
            return 130
    try:
        sink = log.path.open("ab")
    except OSError as exc:
        log.err(f"✗ Could not open the run log: {exc}")
        return 1
    try:
        proc = subprocess.Popen(cmd, env=env, cwd=entry.parent, stdin=subprocess.DEVNULL,
                                stdout=sink, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
    except OSError as exc:
        log.err(f"✗ Failed to launch terminal.py: {exc}")
        return 1
    finally:
        sink.close()
    deadline = time.monotonic() + _START_GRACE
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log.err(f"✗ Freeda Terminal exited immediately (code {proc.returncode}).")
            log.err(f"  log: {short_path(log.path)}")
            return 1
        time.sleep(0.05)
    log.note(f"✓ Freeda Terminal is open (pid {proc.pid})")
    log.note(f"  log: {short_path(log.path)}")
    return 0


def _wake_agent(app_args: list[str], env: dict[str, str], log: WakeLog,
                base_url: str) -> int:
    """Run agent.py in the foreground; the terminal agent owns this terminal."""
    from freeda_cli_agent import _find_agent_entry

    entry = _find_agent_entry()
    if not entry or not Path(entry).is_file():
        log.err("✗ Could not find agent.py. Set FREEDA_AGENT_PATH.")
        return 1

    log.note(f"→ Launching {entry} (terminal)...")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(entry), *app_args],
            env=env,
            cwd=Path(entry).resolve().parent,
        )
    except OSError as exc:
        log.err(f"✗ Failed to launch agent.py: {exc}")
        return 1

    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        log.note("\n→ Interrupted; closing agent...")
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rc = 130

    log.note(f"✓ Agent exited (code {rc})")
    log.note(f"→ Backend left running at {base_url}.")
    log.note("  Stop it with: freeda power down")
    return rc if rc >= 0 else 1