"""`freeda exit` — close the running Freeda orb (same effect as Ctrl+C).

`freeda wake` records the orb's PID in the CLI run-state (``app_pid``). This
command reads that PID and terminates the orb, leaving the inference backend
running — exactly what happens when you press Ctrl+C at the wake prompt.
Stop the backend afterwards with ``freeda power down``.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time

from freeda_cli_config import load_state, update_state
from freeda_cli_utils import pid_alive

GRACE_SECONDS = 5.0


def current_app_pid() -> int | None:
    """Return the live orb PID recorded in the run-state, or None."""
    state = load_state()
    if not state:
        return None
    pid = state.get("app_pid")
    if not pid:
        return None
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    return pid if pid_alive(pid) else None


def _signal(pid: int, sig: int) -> bool:
    """Signal the app, using its process group when it leads one.

    `freeda wake` launches detached apps with ``start_new_session=True``, so
    the app leads its own group and any pywebview helpers go with it. A
    directly-launched app shares the shell's group, so signalling the group
    would be dangerous — fall back to the pid alone in that case.
    """
    try:
        pgid = os.getpgid(pid)
    except OSError:
        pgid = None
    if pgid == pid:
        try:
            os.killpg(pgid, sig)
            return True
        except OSError:
            pass
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def _terminate(pid: int) -> str:
    """Send SIGTERM (what Ctrl+C's cleanup does) and escalate if it lingers."""
    if not _signal(pid, signal.SIGTERM):
        return f"Freeda (pid {pid}) is no longer running."

    deadline = time.monotonic() + GRACE_SECONDS
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return f"Closed Freeda (pid {pid})."
        time.sleep(0.1)

    if _signal(pid, signal.SIGKILL):
        return f"Freeda (pid {pid}) did not exit in time; force-killed."
    return f"Closed Freeda (pid {pid})."


def cmd_exit(args: argparse.Namespace) -> int:
    """Close the orb launched by `freeda wake`, like Ctrl+C."""
    print("⚡ Freeda exit")
    print("─" * 40)

    state = load_state()
    if not state:
        print("✗ Freeda is not running (no state file).", file=sys.stderr)
        print("  Start it with `freeda wake` first.", file=sys.stderr)
        return 1

    pid = state.get("app_pid")
    if not pid:
        print("✗ No running Freeda orb found in the state file.", file=sys.stderr)
        print("  (It may have been launched directly, without `freeda wake`.)",
              file=sys.stderr)
        return 1

    pid = int(pid)
    if not pid_alive(pid):
        print(f"→ Freeda (pid {pid}) is no longer running; clearing stale PID.")
        update_state(app_pid=None)
        return 0

    message = _terminate(pid)
    print(f"✓ {message}")

    # Keep the backend state; only forget the orb.
    update_state(app_pid=None)
    print("→ Backend left running. Stop it with: freeda power down")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda exit")
    ns = parser.parse_args()
    raise SystemExit(cmd_exit(ns))