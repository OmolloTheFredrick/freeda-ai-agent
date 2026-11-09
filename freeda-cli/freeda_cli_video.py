"""`freeda video` — open the standalone Freeda video player.

`freeda video` opens the full player; `freeda video mini` opens the compact
bar. A URL or search may follow the command, and it is loaded as soon as the
window opens. The player is a pywebview window rather than a terminal program,
so it is launched detached with ``video_player.py`` and the command returns
immediately. `freeda video off` closes the video player only; the movie player
(`freeda movie`) is a separate window with its own run-state and is left alone.

Add a trailing `tv` to play on the Android TV instead:
``freeda video "big buck bunny" tv`` searches with yt-dlp and starts the video
in the Freeda TV app (see ``freeda_cli_tv``).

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

from freeda_cli_config import MOVIE_STATE_PATH, VIDEO_STATE_PATH
from freeda_cli_utils import find_bin, pid_alive

# The two players are the same script with a flag, but they are independent
# windows with their own run-state, so opening a film never closes the video
# and ``freeda video off`` never reaches the movie window.
KIND_VIDEO = "video"
KIND_MOVIE = "movie"
_STATE_PATHS = {KIND_VIDEO: VIDEO_STATE_PATH, KIND_MOVIE: MOVIE_STATE_PATH}

# Where each player writes its diagnostics. Truncated on every start, so it
# always describes the most recent run. The movie player keeps its own log so
# the two windows running at once do not clobber each other.
VIDEO_LOG_PATH = Path.home() / ".freeda" / "logs" / "video.log"
MOVIE_LOG_PATH = Path.home() / ".freeda" / "logs" / "movie.log"
_LOG_PATHS = {KIND_VIDEO: VIDEO_LOG_PATH, KIND_MOVIE: MOVIE_LOG_PATH}


def _log_path(kind: str = KIND_VIDEO) -> Path:
    return _LOG_PATHS.get(kind, VIDEO_LOG_PATH)

# How long to wait for a fresh player to prove it is up. The window itself can
# take a moment on first launch; a crash (missing pywebview, bad interpreter)
# fails almost immediately.
_START_TIMEOUT = 2.5

_STOP_WORDS = {"off", "stop", "close", "quit"}
_MODE_WORDS = {"mini", "--mini", "-m"}
# `freeda video <query> tv` routes to the Android TV app instead of this Mac.
_TV_WORDS = {"tv", "television"}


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
# Recorded run state (~/.freeda/video.json, ~/.freeda/movie.json)
# ---------------------------------------------------------------------------
def _state_path(kind: str = KIND_VIDEO) -> Path:
    return _STATE_PATHS.get(kind, VIDEO_STATE_PATH)


def _load_state(kind: str = KIND_VIDEO) -> dict:
    path = _state_path(kind)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not read {path}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(mode: str, target: str, pid: int, kind: str = KIND_VIDEO) -> None:
    path = _state_path(kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(
        {"mode": mode, "target": target, "pid": pid, "kind": kind}, indent=2,
    ))


def _clear_state(kind: str = KIND_VIDEO) -> None:
    try:
        _state_path(kind).unlink()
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


def _row_kind(tokens: list[str]) -> str:
    """``"movie"`` for a player opened with ``--movies``, else ``"video"``."""
    return KIND_MOVIE if any(t in ("--movies", "--movie") for t in tokens[1:]) else KIND_VIDEO


def _player_processes(kind: str | None = None) -> list[tuple[int, str, str]]:
    """Live players as ``(pid, mode, kind)``, inferred from the script's args.

    Pass ``kind`` to narrow to just the video or just the movie player, so each
    command only sees its own windows.
    """
    rows: list[tuple[int, str, str]] = []
    for pid, tokens in _process_table():
        if _is_video_row(tokens) and pid_alive(pid):
            mode = "mini" if any(t in _MODE_WORDS for t in tokens[1:]) else "full"
            rows.append((pid, mode, _row_kind(tokens)))
    if kind is not None:
        rows = [row for row in rows if row[2] == kind]
    return rows


def _player_pids(kind: str = KIND_VIDEO) -> list[int]:
    return [pid for pid, _, _ in _player_processes(kind)]


def _video_processes() -> list[tuple[int, str]]:
    """Live video players as ``(pid, mode)`` -- the video kind only."""
    return [(pid, mode) for pid, mode, _ in _player_processes(KIND_VIDEO)]


def _recorded_pid(kind: str = KIND_VIDEO) -> int | None:
    pid = _load_state(kind).get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid):
        return None
    return pid if any(candidate == pid for candidate in _player_pids(kind)) else None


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
    to_tv = any(str(word).strip().lower() in _TV_WORDS for word in words)
    if to_tv:
        from freeda_cli_tv import parse_tv_words, play_target, stop as tv_stop

        local = [str(word) for word in words
                 if str(word).strip().lower() not in _TV_WORDS]
        first, target = parse_tv_words(local)
        if first in _STOP_WORDS:
            return tv_stop("video")
        return play_target("video", target)

    if len(words) == 1 and words[0].strip().lower() in _STOP_WORDS:
        return _stop(KIND_VIDEO)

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
        _stop(KIND_VIDEO, silent=True)

    return _launch(script, python, mode, target)


def _stop(kind: str = KIND_VIDEO, silent: bool = False) -> int:
    """Stop this kind of player, if any, and forget its recorded run."""
    label = "movie player" if kind == KIND_MOVIE else "video player"
    targets: list[int] = []
    recorded = _recorded_pid(kind)
    if recorded:
        targets.append(recorded)
    for pid in _player_pids(kind):
        if pid not in targets:
            targets.append(pid)
    if not targets:
        _clear_state(kind)
        if not silent:
            print(f"→ No {label} is open.")
        return 0
    if not silent:
        print(f"→ Closing the {label}...")
    for pid in targets:
        _terminate(pid)
    _clear_state(kind)
    if not silent:
        print(f"✓ {label.capitalize()} closed")
    return 0


def _launch(script: Path, python: Path, mode: str, target: str,
            extra_args: list[str] | None = None, kind: str = KIND_VIDEO) -> int:
    env = os.environ.copy()
    log_path = _log_path(kind)

    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(python), str(script)]
    if target:
        cmd.append(target)
    if mode == "mini":
        cmd.append("--mini")
    cmd.extend(extra_args or [])
    try:
        with log_path.open("wb") as log:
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
          f"{'movie player' if kind == KIND_MOVIE else 'video player'}"
          + (f" for {target}" if target else "") + "...")
    if not _wait_for_start(proc):
        _report_failure(proc, kind)
        _clear_state(kind)
        return 1

    _save_state(mode, target, proc.pid, kind=kind)
    print(f"✓ {'Movie' if kind == KIND_MOVIE else 'Video'} playing (pid {proc.pid})")
    print(f"  log: {_short_path(log_path)}")
    return 0


def _wait_for_start(proc: subprocess.Popen) -> bool:
    """True once the player has stayed up past the startup window."""
    deadline = time.monotonic() + _START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        time.sleep(0.25)
    return proc.poll() is None


def _report_failure(proc: subprocess.Popen, kind: str = KIND_VIDEO) -> None:
    label = "movie player" if kind == KIND_MOVIE else "video player"
    print(f"✗ The {label} exited (code {proc.returncode}).", file=sys.stderr)
    tail = _tail_log(kind)
    if tail:
        print("  last lines:", file=sys.stderr)
        for line in tail:
            print(f"  │ {line}", file=sys.stderr)
    print(f"  full log: {_short_path(_log_path(kind))}", file=sys.stderr)


def _tail_log(kind: str = KIND_VIDEO, lines: int = 8) -> list[str]:
    try:
        content = _log_path(kind).read_text(errors="replace").splitlines()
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