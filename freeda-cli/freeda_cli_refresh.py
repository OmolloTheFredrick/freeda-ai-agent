"""`freeda refresh` — close the running Freeda orb and wake it again.

Equivalent to `freeda exit` immediately followed by `freeda wake`. It works
even while another `freeda wake` session is still running in the foreground:
that session simply returns once its orb is closed, and this process launches
the fresh orb.

The inference backend is left untouched, so restarting the orb is quick.
"""
from __future__ import annotations

import argparse
import sys

from freeda_cli_config import load_state, update_state
from freeda_cli_exit import _terminate, current_app_pid
from freeda_cli_wake import cmd_wake


def cmd_refresh(args: argparse.Namespace) -> int:
    """Close the current orb (if any), then run the wake flow again."""
    print("⚡ Freeda refresh")
    print("─" * 40)

    # 1. Close the orb that is currently up, if any.
    pid = current_app_pid()
    if pid:
        print(f"→ Closing running Freeda (pid {pid})...")
        message = _terminate(pid)
        print(f"  ✓ {message}")
        # Only clear the PID once it is really gone, so a waiting `freeda wake`
        # in another terminal does not race us.
        state = load_state() or {}
        if state.get("app_pid") == pid:
            update_state(app_pid=None)
    else:
        print("→ No running Freeda orb to close.")

    # 2. Start it again (ensures the backend is up, then launches the orb).
    print("→ Waking Freeda again...")
    try:
        return cmd_wake(args)
    except KeyboardInterrupt:
        print("\n→ Interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda refresh")
    parser.add_argument("--backend", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--app", default=None)
    parser.add_argument("--debug-mode", "-d", action="store_true")
    parser.add_argument("app_args", nargs=argparse.REMAINDER)
    ns = parser.parse_args()
    raise SystemExit(cmd_refresh(ns))
