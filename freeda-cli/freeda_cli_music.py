"""`freeda music` — open the standalone Freeda music player.

`freeda music` opens the full player; `freeda music mini` opens the compact
bar. The player is a pywebview window rather than a terminal program, so it is
launched detached with ``music_player.py`` and the command returns immediately.
`freeda music off` closes whatever is open.

Add a trailing `tv` to play on the Android TV instead:
``freeda music "lofi beats" tv`` searches with yt-dlp and starts the track in
the Freeda TV app (see ``freeda_cli_tv``).

The player needs ``pywebview`` and ``yt-dlp``, which live in the project's
``.venv`` and not in the CLI's own (pipx) environment, so the launcher runs the
script with that interpreter. Like `freeda radio`, it needs neither the
inference backend nor any model.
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

from freeda_cli_config import MUSIC_STATE_PATH
from freeda_cli_utils import find_bin, pid_alive

# Where the player writes its diagnostics. Truncated on every start, so it
# always describes the most recent run.
MUSIC_LOG_PATH = Path.home() / ".freeda" / "logs" / "music.log"

# How long to wait for a fresh player to prove it is up. The window itself can
# take a moment on first launch; a crash (missing pywebview, bad interpreter)
# fails almost immediately.
_START_TIMEOUT = 2.0

# Directories Homebrew and manual installs use, added to the child's PATH.
_EXTRA_PATH = ("/opt/homebrew/bin", "/usr/local/bin")

# `freeda music <query> tv` routes to the Android TV app instead of this Mac.
_TV_WORDS = {"tv", "television"}


# ---------------------------------------------------------------------------
# The player script and its interpreter
# ---------------------------------------------------------------------------
def _find_script() -> Path | None:
    """Locate ``music_player.py`` next to the CLI, in the cwd, or via env."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_MUSIC_SCRIPT")
    if env_path:
        candidates.append(Path(env_path))
    for env_key in ("FREEDA_ROOT",):
        root = os.environ.get(env_key)
        if root:
            candidates.append(Path(root) / "music_player.py")
    app_path = os.environ.get("FREEDA_APP_PATH")
    if app_path:
        candidates.append(Path(app_path).resolve().parent / "music_player.py")
    here = Path(__file__).resolve().parent
    candidates += [
        Path.cwd() / "music_player.py",
        here.parent / "music_player.py",
        here / "music_player.py",
    ]
    # Also walk up from the cwd, in case the command runs from a subdirectory.
    for parent in Path.cwd().resolve().parents:
        candidates.append(parent / "music_player.py")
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
    env_path = os.environ.get("FREEDA_MUSIC_PYTHON")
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
# Recorded run state (~/.freeda/music.json)
# ---------------------------------------------------------------------------
def _load_state() -> dict:
    try:
        data = json.loads(MUSIC_STATE_PATH.read_text())
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not read {MUSIC_STATE_PATH}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(mode: str, pid: int) -> None:
    MUSIC_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    MUSIC_STATE_PATH.write_text(json.dumps({"mode": mode, "pid": pid}, indent=2))


def _clear_state() -> None:
    try:
        MUSIC_STATE_PATH.unlink()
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


def _is_music_row(tokens: list[str]) -> bool:
    """True only for a Python process actually running ``music_player.py``.

    Requiring the executable to be a Python interpreter (and rejecting ``-c``,
    whose script text can name anything) stops a shell or editor whose command
    line merely mentions the file from being mistaken for the player.
    """
    if not tokens:
        return False
    exe = Path(tokens[0]).name.lower()
    args = tokens[1:]
    if exe == "music_player.py":
        return True
    if not exe.startswith("python"):
        return False
    if "-c" in args:
        return False
    return any(Path(token).name == "music_player.py" for token in args)


def _music_processes() -> list[tuple[int, str]]:
    """Live music players as ``(pid, mode)``, inferred from the script's args."""
    rows: list[tuple[int, str]] = []
    for pid, tokens in _process_table():
        if _is_music_row(tokens) and pid_alive(pid):
            mode = "mini" if "mini" in tokens[1:] else "full"
            rows.append((pid, mode))
    return rows


def _music_pids() -> list[int]:
    return [pid for pid, _ in _music_processes()]


def _recorded_pid() -> int | None:
    pid = _load_state().get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid):
        return None
    return pid if any(candidate == pid for candidate in _music_pids()) else None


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
def cmd_music(args: argparse.Namespace) -> int:
    """Open the full or mini music player, or close it."""
    print("⚡ Freeda music")
    print("─" * 40, flush=True)

    raw = getattr(args, "target", None)
    if raw is None:
        raw = getattr(args, "mode", None)
    tokens = [raw] if isinstance(raw, str) else list(raw or [])
    to_tv = any(str(token).strip().lower() in _TV_WORDS for token in tokens)
    words = [str(token).strip() for token in tokens
             if str(token).strip().lower() not in _TV_WORDS]

    if to_tv:
        from freeda_cli_tv import parse_tv_words, play_target, stop as tv_stop

        wanted, target = parse_tv_words(words)
        if wanted in ("off", "stop", "close", "quit"):
            return tv_stop("music")
        return play_target("music", target)

    wanted = (words[0] if words else "full").strip().lower()
    if len(words) > 1:
        print(f"✗ Unexpected music arguments: {' '.join(words[1:])}", file=sys.stderr)
        print("  Usage: freeda music [full|mini|off] [--mini]", file=sys.stderr)
        print("         freeda music \"<song or URL>\" tv   (play on the TV)", file=sys.stderr)
        return 2
    if wanted in ("off", "stop", "close", "quit"):
        return _stop()
    if wanted not in ("full", "mini"):
        print(f"✗ Unknown option '{wanted}'.", file=sys.stderr)
        print("  Usage: freeda music [full|mini|off] [--mini]", file=sys.stderr)
        return 2
    mode = "mini" if (getattr(args, "mini", False) or wanted == "mini") else "full"

    script = _find_script()
    if script is None:
        print("✗ Could not find music_player.py.", file=sys.stderr)
        print("  Set FREEDA_MUSIC_SCRIPT=/path/to/music_player.py", file=sys.stderr)
        return 1

    python = _find_python(script)
    if python is None:
        print("✗ No Python with pywebview was found for the music player.", file=sys.stderr)
        print(f"  Install it in {script.parent}/.venv (pip install pywebview yt-dlp),", file=sys.stderr)
        print("  or set FREEDA_MUSIC_PYTHON=/path/to/python.", file=sys.stderr)
        return 1

    running = _music_processes()
    if running:
        state = _load_state()
        current = state.get("mode") or running[0][1]
        if current == mode:
            print(f"→ Music player already open ({mode}, pid {running[0][0]}).")
            return 0
        print(f"→ Switching to {'mini' if mode == 'mini' else 'full'}...")
        _stop(silent=True)

    return _launch(script, python, mode)


def _stop(silent: bool = False) -> int:
    """Stop the player, if any, and forget the recorded run."""
    targets: list[int] = []
    recorded = _recorded_pid()
    if recorded:
        targets.append(recorded)
    for pid in _music_pids():
        if pid not in targets:
            targets.append(pid)
    if not targets:
        _clear_state()
        if not silent:
            print("→ No music player is open.")
        return 0
    if not silent:
        print("→ Closing the music player...")
    for pid in targets:
        _terminate(pid)
    _clear_state()
    if not silent:
        print("✓ Music player closed")
    return 0


def _launch(script: Path, python: Path, mode: str) -> int:
    env = os.environ.copy()
    extra = [p for p in _EXTRA_PATH if Path(p).is_dir()]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])

    MUSIC_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(python), str(script)]
    if mode == "mini":
        cmd.append("mini")
    try:
        with MUSIC_LOG_PATH.open("wb") as log:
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
        print(f"✗ Failed to start the music player: {exc}", file=sys.stderr)
        return 1

    print(f"→ Opening the {'mini' if mode == 'mini' else 'full'} player...")
    if not _wait_for_start(proc):
        _report_failure(proc)
        _clear_state()
        return 1

    _save_state(mode, proc.pid)
    print(f"✓ Music playing (pid {proc.pid})")
    print(f"  log: {_short_path(MUSIC_LOG_PATH)}")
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
    print(f"✗ The music player exited (code {proc.returncode}).", file=sys.stderr)
    tail = _tail_log()
    if tail:
        print("  last lines:", file=sys.stderr)
        for line in tail:
            print(f"  │ {line}", file=sys.stderr)
    print(f"  full log: {_short_path(MUSIC_LOG_PATH)}", file=sys.stderr)


def _tail_log(lines: int = 8) -> list[str]:
    try:
        content = MUSIC_LOG_PATH.read_text(errors="replace").splitlines()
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
    parser = argparse.ArgumentParser(prog="freeda music")
    parser.add_argument("target", nargs="*", default=[])
    parser.add_argument("--mini", "-m", action="store_true")
    raise SystemExit(cmd_music(parser.parse_args()))
