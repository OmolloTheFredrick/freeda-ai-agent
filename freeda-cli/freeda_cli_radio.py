"""`freeda radio` — play a Kenyan FM station on this computer.

`freeda radio <station>` starts (or switches to) a station by running
``freeda-tv/radio_local.py <station>`` detached, so the CLI returns immediately
and the player keeps running until `freeda radio off`. `freeda radio off`
stops whatever is playing.

This is purely local audio through `ffplay`: it needs neither the inference
backend nor any model, so it works even before `freeda power up`. The station
list is read straight out of `radio_local.py`, so there is only one place to
add a station.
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
from freeda_cli_utils import pid_alive

# Where the player writes its diagnostics. Truncated on every start, so it
# always describes the most recent run.
RADIO_LOG_PATH = Path.home() / ".freeda" / "logs" / "radio.log"

# How long to wait for a fresh player to prove it is up (ffplay can take a
# moment to open the stream; a missing ffplay fails almost immediately).
_START_TIMEOUT = 5.0

# Directories Homebrew and manual installs use, added to the child's PATH so
# `radio_local.py` can find `ffplay` even when Freeda is launched from a GUI.
_EXTRA_PATH = ("/opt/homebrew/bin", "/usr/local/bin")

# Hosts the local radio streams live on. Used only to recognise an `ffplay`
# that we (or a manual `radio_local.py`) started, so `off` never touches an
# unrelated player.
_STREAM_HOSTS = (
    "atunwadigital.streamguys1.com",
    "streaming.broadcast.radio",
    "surfernetwork.com",
)


# ---------------------------------------------------------------------------
# The player script and its station table
# ---------------------------------------------------------------------------
def _find_script() -> Path | None:
    """Locate ``radio_local.py`` next to the CLI, in the cwd, or via env."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_RADIO_SCRIPT")
    if env_path:
        candidates.append(Path(env_path))
    here = Path(__file__).resolve().parent
    candidates += [
        Path.cwd() / "freeda-tv" / "radio_local.py",
        here.parent / "freeda-tv" / "radio_local.py",
        here / "radio_local.py",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _load_player(script: Path) -> object:
    """Import ``radio_local.py`` by path to read its station table."""
    spec = importlib.util.spec_from_file_location("freeda_radio_local", script)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stations() -> "dict[str, str]":
    script = _find_script()
    if script is None:
        return {}
    return dict(getattr(_load_player(script), "STREAMS", {}))


def _labels() -> "dict[str, str]":
    script = _find_script()
    if script is None:
        return {}
    return dict(getattr(_load_player(script), "STATION_LABELS", {}))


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


def _save_state(station: str, label: str, pid: int) -> None:
    RADIO_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    RADIO_STATE_PATH.write_text(json.dumps(
        {"station": station, "label": label, "pid": pid}, indent=2,
    ))


def _clear_state() -> None:
    try:
        RADIO_STATE_PATH.unlink()
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------------------
# Process discovery
# ---------------------------------------------------------------------------
def _process_table() -> list[tuple[int, list[str], str]]:
    """Return ``(pid, argv_tokens, raw_command)`` for every live process."""
    result = subprocess.run(
        ["ps", "-axo", "pid=,command="],
        text=True, capture_output=True, check=False,
    )
    rows: list[tuple[int, list[str], str]] = []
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
        rows.append((pid, tokens, command))
    return rows


def _is_radio_row(tokens: list[str], command: str) -> bool:
    """True for ``radio_local.py`` or an ``ffplay`` pointed at one of our streams.

    Matching is on whole argument tokens (basename), never a substring of the
    raw command line, so a shell whose ``-c`` text merely *mentions*
    ``radio_local.py`` is never mistaken for the player.
    """
    if not tokens:
        return False
    if any(Path(token).name == "radio_local.py" for token in tokens):
        return True
    if "ffplay" in Path(tokens[0]).name.lower():
        low = command.lower()
        return any(host in low for host in _STREAM_HOSTS)
    return False


def _radio_pids() -> list[int]:
    """PIDs of radio_local.py and the ffplay it drives, excluding this CLI."""
    return [pid for pid, tokens, command in _process_table()
            if _is_radio_row(tokens, command)]


def _pid_is_radio(pid: int) -> bool:
    """True when ``pid`` is one of ours, guarding against PID reuse."""
    return any(candidate == pid and _is_radio_row(tokens, command)
               for candidate, tokens, command in _process_table())


def _recorded_pid() -> int | None:
    """The recorded player PID, when that process is still the player."""
    pid = _load_state().get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid):
        return None
    return pid if _pid_is_radio(pid) else None


def _stop_targets() -> list[tuple[int, bool]]:
    """(pid, is_group_leader) pairs to stop, recorded player first."""
    targets: list[tuple[int, bool]] = []
    recorded = _recorded_pid()
    if recorded:
        targets.append((recorded, True))
    for pid in _radio_pids():
        if all(pid != existing for existing, _ in targets):
            targets.append((pid, False))
    return targets


def _terminate(pid: int, group: bool) -> None:
    """SIGTERM a player, then SIGKILL if it lingers.

    ``group`` signals the whole process group, which reaches the ffplay child
    of the ``radio_local.py`` we started with ``start_new_session=True``.
    """
    def _signal(sig: int) -> None:
        try:
            if group:
                os.killpg(os.getpgid(pid), sig)
            else:
                os.kill(pid, sig)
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
    """Play, switch, or stop the local radio."""
    print("⚡ Freeda radio")
    print("─" * 40, flush=True)

    stations = _stations()
    if not stations:
        print("✗ Could not find radio_local.py.", file=sys.stderr)
        print("  Set FREEDA_RADIO_SCRIPT=/path/to/radio_local.py", file=sys.stderr)
        return 1

    wanted = (getattr(args, "station", None) or "").strip().lower()

    if not wanted:
        print("→ Stations: " + ", ".join(stations))
        print("  Usage: freeda radio <station> | freeda radio off")
        return 0

    if wanted == "off":
        return _stop()

    if wanted not in stations:
        print(f"✗ Unknown station '{wanted}'.", file=sys.stderr)
        print(f"  Choose one of: {', '.join(stations)}", file=sys.stderr)
        return 2

    return _play(wanted, stations)


def _stop() -> int:
    """Stop the player, if any, and forget the recorded run."""
    state = _load_state()
    targets = _stop_targets()
    if not targets:
        _clear_state()
        print("→ No radio is playing.")
        return 0

    label = state.get("label") or state.get("station") or "radio"
    print(f"→ Stopping {label}...")
    for pid, group in targets:
        _terminate(pid, group)
    _clear_state()
    print("✓ Radio stopped")
    return 0


def _play(station: str, stations: "dict[str, str]") -> int:
    """Start (or switch to) ``station``, replacing any current player."""
    script = _find_script()
    if script is None:
        print("✗ Could not find radio_local.py.", file=sys.stderr)
        print("  Set FREEDA_RADIO_SCRIPT=/path/to/radio_local.py", file=sys.stderr)
        return 1

    label = _labels().get(station, station)
    state = _load_state()
    if state and _recorded_pid() and state.get("station") == station:
        print(f"→ {label}")
        print(f"✓ Already playing (pid {_recorded_pid()})")
        return 0

    # Anything playing now is replaced — `freeda radio <station>` is a switch.
    if state or _radio_pids():
        _stop()

    env = os.environ.copy()
    extra = [p for p in _EXTRA_PATH if Path(p).is_dir()]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])

    RADIO_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(script), station]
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
    if not _wait_for_playback(proc):
        _report_failure(proc)
        _clear_state()
        return 1

    _save_state(station, label, proc.pid)
    print(f"✓ Playing (pid {proc.pid})")
    print(f"  log: {_short_path(RADIO_LOG_PATH)}")
    return 0


def _wait_for_playback(proc: subprocess.Popen) -> bool:
    """True once an ffplay child appears, or the player is still alive."""
    deadline = time.monotonic() + _START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            # radio_local.py exited; ffplay might still be starting up on some
            # systems, so give it one last look before declaring failure.
            return bool(_radio_pids())
        if _radio_pids():
            return True
        time.sleep(0.25)
    return proc.poll() is None


def _report_failure(proc: subprocess.Popen) -> None:
    rc = proc.returncode
    print(f"✗ The radio player exited (code {rc}).", file=sys.stderr)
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
    parser.add_argument("station")
    raise SystemExit(cmd_radio(parser.parse_args()))
