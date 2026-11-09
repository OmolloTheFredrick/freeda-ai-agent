"""`freeda radio` — play a Kenyan FM station in the Freeda mini player.

`freeda radio` opens the compact radio mini player on the default station;
`freeda radio <station>` opens (or switches) it to that station. Prev/next in
the player walk the saved stations, and its expanded view lists them all.
`freeda radio list` prints the stations without opening the player, and
`freeda radio off` closes whatever is open.

Add a trailing `tv` to play on the Android TV instead of this Mac:
``freeda radio kiss tv`` sends a ``freedaradio://`` deep link to the Freeda TV
app and starts the stream there (see ``freeda_cli_tv``).

The player is a pywebview window (`radio_player.py`) rather than a terminal
program, so it is launched detached and the command returns immediately. It
streams the station URL through a plain ``<audio>`` element, so it needs neither
``ffplay``/ffmpeg nor the inference backend nor any model — it works before
``freeda power up``. The station list is read straight out of
``freeda-tv/radio_local.py``, so there is still one place to add a station.

The player needs ``pywebview``, which lives in the project's ``.venv`` and not
in the CLI's own (pipx) environment, so the launcher runs the script with that
interpreter.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from freeda_cli_config import RADIO_STATE_PATH
from freeda_cli_utils import find_bin, pid_alive

# Where the player writes its diagnostics. Truncated on every start, so it
# always describes the most recent run.
RADIO_LOG_PATH = Path.home() / ".freeda" / "logs" / "radio.log"

# How long to wait for a fresh player to prove it is up. The window itself can
# take a moment on first launch; a crash (missing pywebview, bad interpreter)
# fails almost immediately.
_START_TIMEOUT = 2.5


# `freeda radio <station> tv` routes to the Android TV app instead of this Mac.
_TV_WORDS = {"tv", "television"}

# ---------------------------------------------------------------------------
# The player script and its station table
# ---------------------------------------------------------------------------
def _find_script() -> Path | None:
    """Locate ``radio_player.py`` next to the CLI, in the cwd, or via env."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_RADIO_PLAYER")
    if env_path:
        candidates.append(Path(env_path))
    for env_key in ("FREEDA_ROOT",):
        root = os.environ.get(env_key)
        if root:
            candidates.append(Path(root) / "radio_player.py")
    app_path = os.environ.get("FREEDA_APP_PATH")
    if app_path:
        candidates.append(Path(app_path).resolve().parent / "radio_player.py")
    here = Path(__file__).resolve().parent
    candidates += [
        Path.cwd() / "radio_player.py",
        here.parent / "radio_player.py",
        here / "radio_player.py",
    ]
    for parent in Path.cwd().resolve().parents:
        candidates.append(parent / "radio_player.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _find_table() -> Path | None:
    """Locate the station table, ``freeda-tv/radio_local.py``."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_RADIO_SCRIPT")
    if env_path:
        candidates.append(Path(env_path))
    root = os.environ.get("FREEDA_ROOT")
    if root:
        candidates.append(Path(root) / "freeda-tv" / "radio_local.py")
    here = Path(__file__).resolve().parent
    candidates += [
        Path.cwd() / "freeda-tv" / "radio_local.py",
        here.parent / "freeda-tv" / "radio_local.py",
        here / "radio_local.py",
    ]
    for parent in Path.cwd().resolve().parents:
        candidates.append(parent / "freeda-tv" / "radio_local.py")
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
    env_path = os.environ.get("FREEDA_RADIO_PYTHON")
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


def _table() -> dict:
    """Read ``STREAMS`` / ``STATION_LABELS`` / ``DEFAULT_STATION``."""
    path = _find_table()
    if path is None:
        return {}
    spec = importlib.util.spec_from_file_location("freeda_radio_local", path)
    if spec is None or spec.loader is None:
        return {}
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {
        "streams": dict(getattr(module, "STREAMS", {})),
        "labels": dict(getattr(module, "STATION_LABELS", {})),
        "default": getattr(module, "DEFAULT_STATION", "kiss"),
    }


# ---------------------------------------------------------------------------
# Recorded run state (~/.freeda/radio.json)
# ---------------------------------------------------------------------------
def _load_state() -> dict:
    try:
        data = json.loads(RADIO_STATE_PATH.read_text())
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not read {RADIO_STATE_PATH}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(station: str, label: str, mode: str, pid: int) -> None:
    RADIO_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    RADIO_STATE_PATH.write_text(json.dumps(
        {"station": station, "label": label, "mode": mode, "pid": pid}, indent=2,
    ))


def _clear_state() -> None:
    try:
        RADIO_STATE_PATH.unlink()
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


def _is_radio_row(tokens: list[str]) -> bool:
    """True only for a Python process actually running ``radio_player.py``.

    Requiring the executable to be a Python interpreter (and rejecting ``-c``,
    whose script text can name anything) stops a shell or editor whose command
    line merely mentions the file from being mistaken for the player.
    """
    if not tokens:
        return False
    exe = Path(tokens[0]).name.lower()
    args = tokens[1:]
    if exe == "radio_player.py":
        return True
    if not exe.startswith("python"):
        return False
    if "-c" in args:
        return False
    return any(Path(token).name == "radio_player.py" for token in args)


def _radio_processes() -> list[tuple[int, str | None, str]]:
    """Live radio players as ``(pid, station, mode)``, inferred from argv."""
    rows: list[tuple[int, str | None, str]] = []
    for pid, tokens in _process_table():
        if not (_is_radio_row(tokens) and pid_alive(pid)):
            continue
        args = tokens[1:]
        mode = "full" if "--full" in args else "mini"
        station = next((a.strip().lower() for a in args if not a.startswith("-")), None)
        rows.append((pid, station, mode))
    return rows


def _radio_pids() -> list[int]:
    return [pid for pid, _, _ in _radio_processes()]


def _recorded_pid() -> int | None:
    pid = _load_state().get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid):
        return None
    return pid if any(candidate == pid for candidate in _radio_pids()) else None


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
def cmd_radio(args: argparse.Namespace) -> int:
    """Open, switch, list, or stop the local radio."""
    print("⚡ Freeda radio")
    print("─" * 40, flush=True)

    table = _table()
    streams: dict[str, str] = table.get("streams", {})
    if not streams:
        print("✗ Could not find the radio station table.", file=sys.stderr)
        print("  Expected freeda-tv/radio_local.py; set FREEDA_RADIO_SCRIPT to override.",
              file=sys.stderr)
        return 1

    labels: dict[str, str] = table.get("labels", {})
    raw = getattr(args, "station", None)
    tokens = [raw] if isinstance(raw, str) else list(raw or [])
    to_tv = any(str(token).strip().lower() in _TV_WORDS for token in tokens)
    words = [str(token).strip() for token in tokens
             if str(token).strip().lower() not in _TV_WORDS]
    wanted = " ".join(word for word in words if word).strip().lower()
    full = bool(getattr(args, "full", False))

    if to_tv:
        return _on_tv(wanted, streams, labels)

    if wanted in ("off", "stop", "close", "quit"):
        return _stop()
    if wanted in ("list", "stations", "ls"):
        _print_stations(streams, labels)
        return 0
    if wanted and wanted not in streams:
        print(f"✗ Unknown station '{wanted}'.", file=sys.stderr)
        print(f"  Choose one of: {', '.join(streams)}", file=sys.stderr)
        return 2

    station = wanted or (table.get("default") or next(iter(streams)))
    if station not in streams:
        station = next(iter(streams))
    label = labels.get(station) or station

    if not wanted:
        _print_stations(streams, labels)
    return _play(station, label, "full" if full else "mini")


def _print_stations(streams: dict[str, str], labels: dict[str, str]) -> None:
    print("→ Stations:")
    for key in streams:
        print(f"    {key:<9} {labels.get(key, key)}")
    print("  Usage: freeda radio <station> | freeda radio list | freeda radio off")
    print("         freeda radio <station> tv   (play on the Android TV)")


def _on_tv(wanted: str, streams: dict[str, str], labels: dict[str, str]) -> int:
    """Handle ``freeda radio ... tv`` by pushing a deep link to the TV."""
    from freeda_cli_tv import play_radio, stop as tv_stop

    if wanted in ("off", "stop", "close", "quit"):
        return tv_stop("radio")
    if wanted in ("list", "stations", "ls"):
        _print_stations(streams, labels)
        return 0
    if wanted and wanted not in streams:
        print(f"✗ Unknown station '{wanted}'.", file=sys.stderr)
        print(f"  Choose one of: {', '.join(streams)}", file=sys.stderr)
        return 2
    return play_radio(wanted or None)


def _stop(silent: bool = False) -> int:
    """Stop the player, if any, and forget the recorded run."""
    targets: list[int] = []
    recorded = _recorded_pid()
    if recorded:
        targets.append(recorded)
    for pid in _radio_pids():
        if pid not in targets:
            targets.append(pid)
    if not targets:
        _clear_state()
        if not silent:
            print("→ No radio is playing.")
        return 0
    if not silent:
        state = _load_state()
        label = state.get("label") or state.get("station") or "radio"
        print(f"→ Stopping {label}...")
    for pid in targets:
        _terminate(pid)
    _clear_state()
    if not silent:
        print("✓ Radio closed")
    return 0


def _play(station: str, label: str, mode: str) -> int:
    """Open (or switch to) ``station`` in the mini/full player."""
    script = _find_script()
    if script is None:
        print("✗ Could not find radio_player.py.", file=sys.stderr)
        print("  Set FREEDA_RADIO_PLAYER=/path/to/radio_player.py", file=sys.stderr)
        return 1

    python = _find_python(script)
    if python is None:
        print("✗ No Python with pywebview was found for the radio player.", file=sys.stderr)
        print(f"  Install it in {script.parent}/.venv (pip install pywebview),", file=sys.stderr)
        print("  or set FREEDA_RADIO_PYTHON=/path/to/python.", file=sys.stderr)
        return 1

    running = _radio_processes()
    if running:
        state = _load_state()
        if _recorded_pid() is not None:
            cur_station = (state.get("station") or "").lower()
            cur_mode = state.get("mode") or running[0][2]
        else:
            cur_station, _, cur_mode = running[0]
        if cur_station == station and cur_mode == mode:
            print(f"→ {label}")
            print(f"✓ Already playing ({mode}, pid {running[0][0]})")
            return 0
        print(f"→ Switching to {label}...")
        _stop(silent=True)

    return _launch(script, python, station, label, mode)


def _launch(script: Path, python: Path, station: str, label: str, mode: str) -> int:
    env = os.environ.copy()
    root = str(script.parent)
    env["PYTHONPATH"] = os.pathsep.join([root, env["PYTHONPATH"]]) if env.get("PYTHONPATH") else root

    RADIO_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(python), str(script), station]
    if mode == "full":
        cmd.append("--full")
    try:
        with RADIO_LOG_PATH.open("wb") as log:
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
        print(f"✗ Failed to start the radio player: {exc}", file=sys.stderr)
        return 1

    print(f"→ {label}")
    if not _wait_for_start(proc):
        _report_failure(proc)
        _clear_state()
        return 1

    _save_state(station, label, mode, proc.pid)
    print(f"✓ Playing ({mode}, pid {proc.pid})")
    print(f"  log: {_short_path(RADIO_LOG_PATH)}")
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
    print(f"✗ The radio player exited (code {proc.returncode}).", file=sys.stderr)
    tail = _tail_log()
    if tail:
        print("  last lines:", file=sys.stderr)
        for line in tail:
            print(f"  │ {line}", file=sys.stderr)
    print(f"  full log: {_short_path(RADIO_LOG_PATH)}", file=sys.stderr)


def _tail_log(lines: int = 8) -> list[str]:
    try:
        content = RADIO_LOG_PATH.read_text(errors="replace").splitlines()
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
    parser = argparse.ArgumentParser(prog="freeda radio")
    parser.add_argument("station", nargs="*", default=[])
    parser.add_argument("--full", action="store_true")
    raise SystemExit(cmd_radio(parser.parse_args()))
