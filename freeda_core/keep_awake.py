"""Hold a macOS power assertion for a long-lived Freeda process.

The mobile bridge and the Expo dev server are useful only while the Mac is
reachable. ``caffeinate -ims -w <pid>`` keeps idle system and disk sleep off for
as long as that PID lives; the display may still sleep, which is what the owner
asked for (``-d`` is deliberately absent). On other platforms, and with
``FREEDA_KEEP_AWAKE=0``, this module does nothing.

The watcher is recorded in ``~/.freeda/keep_awake.<pid>.pid``. The bridge
restarts itself with ``os.execv``, which keeps the PID, so a second start after a
re-exec reuses the existing watcher instead of accumulating duplicates.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# -i idle system sleep, -m disk sleep, -s system sleep (AC only). No -d: the
# display is allowed to sleep, so the Mac stays reachable without lighting up.
KEEP_AWAKE_FLAGS = ("-i", "-m", "-s")

_STATE_DIR = Path.home() / ".freeda"


def _platform() -> str:
    """Indirection so tests can exercise the Darwin path on any host."""
    return sys.platform


def _dir() -> Path:
    return Path(os.environ.get("FREEDA_KEEP_AWAKE_DIR") or _STATE_DIR)


def _pidfile(pid: int) -> Path:
    return _dir() / f"keep_awake.{pid}.pid"


def enabled() -> bool:
    """Whether this process should hold an assertion."""
    return _platform() == "darwin" and os.environ.get("FREEDA_KEEP_AWAKE", "1") != "0"


def _watching_pid(pid: int) -> int:
    """The live caffeinate PID recorded for ``pid``, or 0.

    A stale or recycled PID is ignored: the recorded process must still be
    ``caffeinate`` and must still be watching this PID.
    """
    try:
        recorded = int(_pidfile(pid).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0
    if recorded <= 0:
        return 0
    try:
        os.kill(recorded, 0)
    except OSError:
        return 0
    try:
        command = subprocess.run(
            ["ps", "-p", str(recorded), "-o", "command="],
            capture_output=True, text=True, timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    if "caffeinate" in command and f"-w {pid}" in command:
        return recorded
    return 0


def start(pid: int | None = None) -> int:
    """Start or reuse a watcher; return its PID, or 0 when skipped.

    Never raises: a missing ``caffeinate`` must not stop the bridge or Metro.
    """
    if not enabled():
        return 0
    target = int(pid or os.getpid())
    existing = _watching_pid(target)
    if existing:
        return existing
    try:
        proc = subprocess.Popen(
            ["caffeinate", *KEEP_AWAKE_FLAGS, "-w", str(target)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return 0
    try:
        _dir().mkdir(parents=True, exist_ok=True)
        _pidfile(target).write_text(f"{proc.pid}\n", encoding="utf-8")
    except OSError:
        pass
    return proc.pid


def stop(pid: int | None = None) -> None:
    """Terminate the watcher recorded for ``pid``, if any. Best effort."""
    target = int(pid or os.getpid())
    watcher = _watching_pid(target)
    if watcher:
        try:
            os.kill(watcher, 15)
        except OSError:
            pass
    try:
        _pidfile(target).unlink()
    except OSError:
        pass