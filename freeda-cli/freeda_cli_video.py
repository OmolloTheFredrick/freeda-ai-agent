"""`freeda video` — open the standalone Freeda video player.

`freeda video` opens the full player; `freeda video mini` opens the compact
bar. A URL or search may follow the command, and it is loaded as soon as the
window opens. The player is a pywebview window rather than a terminal program,
so it is launched detached with ``video_player.py`` and the command returns
immediately. `freeda video off` closes whatever is open.

The player needs ``pywebview`` and ``yt-dlp``, which live in the project's
``.venv`` and not in the CLI's own (pipx) environment, so the launcher runs the
script with that interpreter. Like `freeda music` and `freeda radio`, it needs
neither the inference backend nor any model.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from freeda_cli_config import VIDEO_STATE_PATH
from freeda_cli_utils import find_bin, pid_alive

# Where the player writes its diagnostics. Truncated on every start, so it
# always describes the most recent run.
VIDEO_LOG_PATH = Path.home() / ".freeda" / "logs" / "video.log"

# How long to wait for a fresh player to prove it is up. The window itself can
# take a moment on first launch; a crash (missing pywebview, bad interpreter)
# fails almost immediately.
_START_TIMEOUT = 2.5

_STOP_WORDS = {"off", "stop", "close", "quit"}
_MODE_WORDS = {"mini", "--mini", "-m"}


# ---------------------------------------------------------------------------
# The player script and its interpreter
# ---------------------------------------------------------------------------
def _find_script() -> Path | None:
    """Locate ``video_player.py`` next to the CLI, in the cwd, or via env."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_VIDEO_SCRIPT")
    if env_path:
        candidates.append(Path(env_path))
    for env_key in ("FREEDA_ROOT",):
        root = os.environ.get(env_key)
        if root:
            candidates.append(Path(root) / "video_player.py")
    app_path = os.environ.get("FREEDA_APP_PATH")
    if app_path:
        candidates.append(Path(app_path).resolve().parent / "video_player.py")
    here = Path(__file__).resolve().parent
    candidates += [
        Path.cwd() / "video_player.py",
        here.parent / "video_player.py",
        here / "video_player.py",
    ]
    for parent in Path.cwd().resolve().parents:
        candidates.append(parent / "video_player.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _find_python(script: Path) -> Path | None:
    """Pick an interpreter that can import pywebview (the project ``.venv``).

    The CLI's own environment (pipx) has no GUI dependencies, so it cannot run
    the player; the project venv next to the script is the intended one.
    """
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_VIDEO_PYTHON")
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
# Recorded run state (~/.freeda/video.json)
# ---------------------------------------------------------------------------
def _load_state() -> dict:
    try:
        data = json.loads(VIDEO_STATE_PATH.read_text())
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not read {VIDEO_STATE_PATH}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(mode: str, target: str, pid: int, movie: bool = False) -> None:
    VIDEO_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    VIDEO_STATE_PATH.write_text(json.dumps(
        {"mode": mode, "target": target, "pid": pid, "movie": bool(movie)}, indent=2,
    ))


def _clear_state() -> None:
    try:
        VIDEO_STATE_PATH.unlink()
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


def _is_video_row(tokens: list[str]) -> bool:
    """True only for a Python process actually running ``video_player.py``.

    Requiring the executable to be a Python interpreter (and rejecting ``-c``,
    whose script text can name anything) stops a shell or editor whose command
    line merely mentions the file from being mistaken for the player.
    """
    if not tokens:
        return False
    exe = Path(tokens[0]).name.lower()
    args = tokens[1:]
    if exe == "video_player.py":
        return True
    if not exe.startswith("python"):
        return False
    if "-c" in args:
        return False
    return any(Path(token).name == "video_player.py" for token in args)


def _video_processes() -> list[tuple[int, str]]:
    """Live video players as ``(pid, mode)``, inferred from the script's args."""
    rows: list[tuple[int, str]] = []
    for pid, tokens in _process_table():
        if _is_video_row(tokens) and pid_alive(pid):
            mode = "mini" if any(t in _MODE_WORDS for t in tokens[1:]) else "full"
            rows.append((pid, mode))
    return rows


def _video_pids() -> list[int]:
    return [pid for pid, _ in _video_processes()]


def _recorded_pid() -> int | None:
    pid = _load_state().get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid):
        return None
    return pid if any(candidate == pid for candidate in _video_pids()) else None


def _terminate(pid: int) -> None:
    """SIGTERM a player, then SIGKILL if it lingers.

    The player is started with ``start_new_session=True``, so signalling its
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
def cmd_video(args: argparse.Namespace) -> int:
    """Open the full or mini video player, or close it."""
    print("⚡ Freeda video")
    print("─" * 40, flush=True)

    words = list(getattr(args, "target", None) or [])
    if len(words) == 1 and words[0].strip().lower() in _STOP_WORDS:
        return _stop()

    mini = bool(getattr(args, "mini", False))
    if words and words[0].strip().lower() in _MODE_WORDS:
        mini = True
        words = words[1:]
    target = " ".join(w.strip() for w in words if w.strip()).strip()
    mode = "mini" if mini else "full"

    script = _find_script()
    if script is None:
        print("✗ Could not find video_player.py.", file=sys.stderr)
        print("  Set FREEDA_VIDEO_SCRIPT=/path/to/video_player.py", file=sys.stderr)
        return 1

    python = _find_python(script)
    if python is None:
        print("✗ No Python with pywebview was found for the video player.", file=sys.stderr)
        print(f"  Install it in {script.parent}/.venv (pip install pywebview yt-dlp),",
              file=sys.stderr)
        print("  or set FREEDA_VIDEO_PYTHON=/path/to/python.", file=sys.stderr)
        return 1

    running = _video_processes()
    if running:
        state = _load_state()
        cur_mode = state.get("mode") or running[0][1]
        cur_target = (state.get("target") or "").strip()
        # With no target, any open player is already "the video player": focus it.
        # With a target, only re-open when it is the same one, so a new link plays.
        same = (mode == cur_mode) and (not target or target == cur_target)
        if same:
            print(f"→ Video player already open ({mode}, pid {running[0][0]}).")
            return 0
        print("→ Switching video player...")
        _stop(silent=True)

    return _launch(script, python, mode, target)


def _stop(silent: bool = False) -> int:
    """Stop the player, if any, and forget the recorded run."""
    targets: list[int] = []
    recorded = _recorded_pid()
    if recorded:
        targets.append(recorded)
    for pid in _video_pids():
        if pid not in targets:
            targets.append(pid)
    if not targets:
        _clear_state()
        if not silent:
            print("→ No video player is open.")
        return 0
    if not silent:
        print("→ Closing the video player...")
    for pid in targets:
        _terminate(pid)
    _clear_state()
    if not silent:
        print("✓ Video player closed")
    return 0


def _launch(script: Path, python: Path, mode: str, target: str,
            extra_args: list[str] | None = None, movie: bool = False) -> int:
    env = os.environ.copy()

    VIDEO_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(python), str(script)]
    if target:
        cmd.append(target)
    if mode == "mini":
        cmd.append("--mini")
    cmd.extend(extra_args or [])
    try:
        with VIDEO_LOG_PATH.open("wb") as log:
            proc = subprocess.Popen(
                cmd,
                env=env,
                cwd=str(script.parent),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as exc:
        print(f"✗ Failed to start the video player: {exc}", file=sys.stderr)
        return 1

    print(f"→ Opening the {'mini' if mode == 'mini' else 'full'} "
          f"{'movie player' if movie else 'video player'}"
          + (f" for {target}" if target else "") + "...")
    if not _wait_for_start(proc):
        _report_failure(proc)
        _clear_state()
        return 1

    _save_state(mode, target, proc.pid, movie=movie)
    print(f"✓ Video playing (pid {proc.pid})")
    print(f"  log: {_short_path(VIDEO_LOG_PATH)}")
    return 0


def _wait_for_start(proc: subprocess.Popen) -> bool:
    """True once the player has stayed up past the startup window."""
    deadline = time.monotonic() + _START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        time.sleep(0.25)
    return proc.poll() is None


def _report_failure(proc: subprocess.Popen) -> None:
    print(f"✗ The video player exited (code {proc.returncode}).", file=sys.stderr)
    tail = _tail_log()
    if tail:
        print("  last lines:", file=sys.stderr)
        for line in tail:
            print(f"  │ {line}", file=sys.stderr)
    print(f"  full log: {_short_path(VIDEO_LOG_PATH)}", file=sys.stderr)


def _tail_log(lines: int = 8) -> list[str]:
    try:
        content = VIDEO_LOG_PATH.read_text(errors="replace").splitlines()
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
    parser = argparse.ArgumentParser(prog="freeda video")
    parser.add_argument("target", nargs="*", default=[])
    parser.add_argument("--mini", "-m", action="store_true")
    raise SystemExit(cmd_video(parser.parse_args()))