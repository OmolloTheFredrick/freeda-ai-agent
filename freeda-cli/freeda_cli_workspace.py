"""Launch and manage Freeda's full desktop workspace (via `freeda wake`).

``freeda wake workspace`` opens ``workspace.py`` as its own window: the chat UI
with the session list, the mode switch, the orb dock, and the diagnostics panel.
``freeda wake workspace off`` closes it, ``freeda wake workspace restart``
reloads it in place (same PID and place on screen; see ``inplace_restart``), and
``freeda wake workspace status`` reports whether it is running.

The workspace is a pywebview window, so it is launched detached and the command
returns immediately; ``--debug-mode`` instead runs it attached and streams its
diagnostics. It imports ``assistant``, ``local_qwen_client`` and the
rest of the app, which live with the project rather than in the CLI's own
(pipx) environment, so the launcher runs the script with the project's
``.venv`` interpreter and with the project root as its working directory.

It is separate from the orb in `freeda wake`: ``workspace.py`` opens on its own,
and it is also the same UI that ``freeda.py`` embeds, so it is handy when only
the workspace is wanted. The inference backend is not started here; use
``freeda power up`` (or ``freeda wake``) first if you want local replies.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from freeda_cli_config import WORKSPACE_STATE_PATH
from freeda_cli_utils import find_bin, pid_alive, request_restart

# Where the workspace writes its diagnostics. Truncated on every start, so it
# always describes the most recent run.
WORKSPACE_LOG_PATH = Path.home() / ".freeda" / "logs" / "workspace.log"

# How long to wait for a fresh window to prove it is up. Importing the app's
# modules takes a moment; a crash (missing dependency, bad interpreter) fails
# almost immediately.
_START_TIMEOUT = 3.0

_STOP_WORDS = {"off", "stop", "close", "quit"}
_START_WORDS = {"open", "start", "launch", "on"}
_STATUS_WORDS = {"status", "state", "ps"}
_RESTART_WORDS = {"restart", "reload", "refresh"}

# Directories Homebrew and manual installs use, added to the child's PATH.
_EXTRA_PATH = ("/opt/homebrew/bin", "/usr/local/bin")


# ---------------------------------------------------------------------------
# The workspace script and its interpreter
# ---------------------------------------------------------------------------
def _find_script() -> Path | None:
    """Locate ``workspace.py`` next to the CLI, in the cwd, or via env."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_WORKSPACE_SCRIPT")
    if env_path:
        candidates.append(Path(env_path))
    for env_key in ("FREEDA_ROOT",):
        root = os.environ.get(env_key)
        if root:
            candidates.append(Path(root) / "workspace.py")
    app_path = os.environ.get("FREEDA_APP_PATH")
    if app_path:
        candidates.append(Path(app_path).resolve().parent / "workspace.py")
    here = Path(__file__).resolve().parent
    candidates += [
        Path.cwd() / "workspace.py",
        here.parent / "workspace.py",
        here / "workspace.py",
    ]
    # Also walk up from the cwd, in case the command runs from a subdirectory.
    for parent in Path.cwd().resolve().parents:
        candidates.append(parent / "workspace.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _find_python(script: Path) -> Path | None:
    """Pick an interpreter that can import pywebview (the project ``.venv``).

    The CLI's own environment (pipx) has no GUI dependencies, so it cannot run
    the workspace; the project venv next to the script is the intended one.
    """
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_WORKSPACE_PYTHON")
    if env_path:
        candidates.append(Path(env_path))
    root = script.parent
    candidates += [
        root / ".venv" / "bin" / "python",
        root / ".venv" / "bin" / "python3",
    ]
    found = find_bin(["python3", "python"])
    if found:
        candidates.append(found)
    candidates.append(Path(sys.executable))
    for candidate in candidates:
        if candidate.is_file() and _has_webview(candidate):
            return candidate
    return None


def _has_webview(python: Path) -> bool:
    try:
        result = subprocess.run(
            [str(python), "-c", "import webview"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


# ---------------------------------------------------------------------------
# Recorded run state (~/.freeda/workspace.json)
# ---------------------------------------------------------------------------
def _load_state() -> dict:
    try:
        data = json.loads(WORKSPACE_STATE_PATH.read_text())
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not read {WORKSPACE_STATE_PATH}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(pid: int, script: Path) -> None:
    WORKSPACE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    WORKSPACE_STATE_PATH.write_text(json.dumps(
        {"pid": pid, "script": str(script)}, indent=2,
    ))


def _clear_state() -> None:
    try:
        WORKSPACE_STATE_PATH.unlink()
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------------------
# Process discovery
# ---------------------------------------------------------------------------
def _process_table() -> list[tuple[int, list[str]]]:
    result = subprocess.run(
        ["ps", "-axo", "pid=,command="],
        text=True, capture_output=True, check=False,
    )
    rows: list[tuple[int, list[str]]] = []
    mine = os.getpid()
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        pid_str, _, command = line.partition(" ")
        try:
            pid = int(pid_str)
        except ValueError:
            continue
        if pid == mine:
            continue
        try:
            tokens = shlex.split(command)
        except ValueError:
            tokens = command.split()
        rows.append((pid, tokens))
    return rows


def _is_workspace_row(tokens: list[str]) -> bool:
    """True only for a Python process actually running ``workspace.py``.

    Requiring the executable to be a Python interpreter (and rejecting ``-c``,
    whose script text can name anything) stops a shell or editor whose command
    line merely mentions the file from being mistaken for the window. The main
    app runs ``freeda.py`` (which merely imports ``workspace``), so it never
    matches here.
    """
    if not tokens:
        return False
    exe = Path(tokens[0]).name.lower()
    args = tokens[1:]
    if exe == "workspace.py":
        return True
    if not exe.startswith("python"):
        return False
    if "-c" in args:
        return False
    return any(Path(token).name == "workspace.py" for token in args)


def _workspace_pids() -> list[int]:
    return [pid for pid, tokens in _process_table()
            if _is_workspace_row(tokens) and pid_alive(pid)]


def _recorded_pid() -> int | None:
    pid = _load_state().get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid):
        return None
    return pid if any(candidate == pid for candidate in _workspace_pids()) else None


def _terminate(pid: int) -> None:
    """SIGTERM the window, then SIGKILL if it lingers.

    The workspace is started with ``start_new_session=True``, so signalling its
    process group also reaches anything pywebview spawned under it.
    """
    def _signal(sig: int) -> None:
        try:
            os.killpg(os.getpgid(pid), sig)
        except (OSError, ProcessLookupError, PermissionError):
            try:
                os.kill(pid, sig)
            except OSError:
                pass

    _signal(signal.SIGTERM)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return
        time.sleep(0.1)
    _signal(signal.SIGKILL)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_workspace(args: argparse.Namespace) -> int:
    """Open, close, restart, or report the Freeda workspace window."""
    print("⚡ Freeda workspace")
    print("─" * 40, flush=True)

    action = (getattr(args, "action", None) or "open").strip().lower()
    if action in _STOP_WORDS:
        return _stop()
    if action in _STATUS_WORDS:
        return _status()
    restart = action in _RESTART_WORDS
    if not restart and action not in _START_WORDS:
        print(f"✗ Unknown option '{action}'.", file=sys.stderr)
        print("  Usage: freeda wake workspace [open|off|restart|status]",
              file=sys.stderr)
        return 2

    # An in-place restart: the running window re-execs itself, keeping its PID
    # and place on screen (see ``inplace_restart``). If nothing is open, fall
    # through and launch a fresh one.
    if restart and restart_running():
        return 0
    if restart:
        print("→ Freeda workspace is not open; opening it.")

    script = _find_script()
    if script is None:
        print("✗ Could not find workspace.py.", file=sys.stderr)
        print("  Set FREEDA_WORKSPACE_SCRIPT=/path/to/workspace.py", file=sys.stderr)
        return 1

    python = _find_python(script)
    if python is None:
        print("✗ No Python with pywebview was found for the workspace.", file=sys.stderr)
        print(f"  Install it in {script.parent}/.venv (pip install pywebview),",
              file=sys.stderr)
        print("  or set FREEDA_WORKSPACE_PYTHON=/path/to/python.", file=sys.stderr)
        return 1

    running = _workspace_pids()
    if running and not restart:
        print(f"→ Freeda workspace already open (pid {running[0]}).")
        return 0
    if running:
        print("→ Restarting the workspace...")
        _stop(silent=True)

    debug = bool(getattr(args, "debug", False))
    log = getattr(args, "log", None)
    return _launch(script, python, debug=debug, log=log)


def _status() -> int:
    """Report whether the workspace window is running."""
    pids = _workspace_pids()
    if not pids:
        _clear_state()
        print("→ Freeda workspace is not open.")
        return 0
    print(f"→ Freeda workspace is running (pid {pids[0]}).")
    print(f"  log: {_short_path(WORKSPACE_LOG_PATH)}")
    if len(pids) > 1:
        print(f"  ({len(pids)} windows open: {', '.join(str(p) for p in pids)})")
    return 0


def restart_running() -> bool:
    """Ask a live workspace window to restart in place.

    True when one was found and signalled; the window re-execs itself, keeping
    its PID and place on screen (see ``inplace_restart``). False when it is not
    open.
    """
    pids = _workspace_pids()
    if not pids:
        return False
    print(f"→ Restarting the workspace in place (pid {pids[0]})...")
    ok = False
    for pid in pids:
        ok = request_restart(pid) or ok
    print("✓ Freeda workspace restarting" if ok else "✗ Could not reach the workspace")
    return True


def _stop(silent: bool = False) -> int:
    """Stop the workspace, if any, and forget the recorded run."""
    targets: list[int] = []
    recorded = _recorded_pid()
    if recorded:
        targets.append(recorded)
    for pid in _workspace_pids():
        if pid not in targets:
            targets.append(pid)
    if not targets:
        _clear_state()
        if not silent:
            print("→ Freeda workspace is not open.")
        return 0
    if not silent:
        print("→ Closing the Freeda workspace...")
    for pid in targets:
        _terminate(pid)
    _clear_state()
    if not silent:
        print("✓ Freeda workspace closed")
    return 0


def _launch(script: Path, python: Path, debug: bool = False, log=None) -> int:
    env = os.environ.copy()
    extra = [p for p in _EXTRA_PATH if Path(p).is_dir()]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])

    WORKSPACE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(python), str(script)]
    if debug:
        return _launch_attached(script, cmd, env, log)
    return _launch_detached(script, cmd, env)


def _launch_detached(script: Path, cmd: list[str], env: dict[str, str]) -> int:
    """Start the workspace in its own session and return to the shell."""
    try:
        with WORKSPACE_LOG_PATH.open("wb") as log_file:
            proc = subprocess.Popen(
                cmd,
                env=env,
                cwd=str(script.parent),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as exc:
        print(f"✗ Failed to start the Freeda workspace: {exc}", file=sys.stderr)
        return 1

    print("→ Opening the Freeda workspace...")
    if not _wait_for_start(proc):
        _report_failure(proc)
        _clear_state()
        return 1

    _save_state(proc.pid, script)
    print(f"✓ Freeda workspace running (pid {proc.pid})")
    print(f"  log: {_short_path(WORKSPACE_LOG_PATH)}")
    return 0


def _launch_attached(script: Path, cmd: list[str], env: dict[str, str], log) -> int:
    """Run the workspace attached, streaming its diagnostics (--debug-mode).

    Owns the terminal until the window closes (Ctrl+C also closes it). Output
    streams through `log`'s banner when `freeda wake` supplies one, and straight
    to the terminal otherwise.
    """
    print("→ Opening the Freeda workspace (attached; Ctrl+C closes it)...")
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            cwd=str(script.parent),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        print(f"✗ Failed to start the Freeda workspace: {exc}", file=sys.stderr)
        return 1

    _save_state(proc.pid, script)
    print(f"✓ Freeda workspace running (pid {proc.pid})")

    label = "workspace (workspace.py)"
    if log is not None:
        from freeda_cli_logs import pump
        log.open_process(label, proc.pid)
        reader = threading.Thread(target=pump, args=(proc.stdout, log, label),
                                  daemon=True)
    else:
        reader = threading.Thread(target=_stream, args=(proc.stdout,), daemon=True)
    reader.start()

    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        print("\n→ Interrupted; closing workspace...")
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rc = 130
    finally:
        # Only forget the PID if a newer run has not already replaced it.
        if _load_state().get("pid") == proc.pid:
            _clear_state()

    reader.join(timeout=2)
    if log is not None:
        log.close_process(label, proc.pid)
    print(f"✓ Freeda workspace exited (code {rc})")
    return rc


def _stream(pipe) -> None:
    """Forward a child's output to this terminal until EOF (no wake log)."""
    with pipe:
        for line in pipe:
            sys.stdout.write(line)
            sys.stdout.flush()


def _wait_for_start(proc: subprocess.Popen) -> bool:
    """True once the window has stayed up past the startup window."""
    deadline = time.monotonic() + _START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        time.sleep(0.25)
    return proc.poll() is None


def _report_failure(proc: subprocess.Popen) -> None:
    print(f"✗ The Freeda workspace exited (code {proc.returncode}).", file=sys.stderr)
    tail = _tail_log()
    if tail:
        print("  last lines:", file=sys.stderr)
        for line in tail:
            print(f"  │ {line}", file=sys.stderr)
    print(f"  full log: {_short_path(WORKSPACE_LOG_PATH)}", file=sys.stderr)


def _tail_log(lines: int = 8) -> list[str]:
    try:
        content = WORKSPACE_LOG_PATH.read_text(errors="replace").splitlines()
    except OSError:
        return []
    cleaned = [line.replace("\x1b[2K", "").strip() for line in content]
    return [line for line in cleaned if line][-lines:]


def _short_path(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda wake workspace")
    parser.add_argument("action", nargs="?", default="open")
    parser.add_argument("--debug-mode", "-d", action="store_true",
                        dest="debug")
    raise SystemExit(cmd_workspace(parser.parse_args()))
