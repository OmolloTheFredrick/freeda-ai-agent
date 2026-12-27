"""Port management for the mobile bridge.

Extracted from ``mobile_bridge`` — finding and reaping a previous bridge
process before binding the port."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

# ---------------------------------------------------------------------------
# Port management: clean up a previous bridge before binding
# ---------------------------------------------------------------------------
def _pids_on_port(port: int):
    """Return the PIDs listening on `port`. Empty list if the port is free."""
    pids = set()

    # 1. lsof: available on macOS and most Linux distros
    try:
        out = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        for line in out.splitlines():
            line = line.strip()
            if line.isdigit():
                pids.add(int(line))
    except (OSError, subprocess.SubprocessError):
        pass

    # 2. ss: Linux fallback
    if not pids:
        try:
            out = subprocess.run(
                ["ss", "-ltnp", f"sport = :{port}"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            import re
            for m in re.finditer(r"pid=(\d+)", out):
                pids.add(int(m.group(1)))
        except (OSError, subprocess.SubprocessError):
            pass

    # 3. lsof fallback without -t (older versions)
    if not pids:
        try:
            out = subprocess.run(
                ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            for line in out.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    pids.add(int(parts[1]))
        except (OSError, subprocess.SubprocessError):
            pass

    return sorted(pids)


def _cmdline(pid: int) -> str:
    """Best-effort command line of a process, for identifying it."""
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
        return out
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_previous_bridge(pid: int) -> bool:
    """True if `pid` looks like a previous run of this bridge, not some other service."""
    cmd = _cmdline(pid)
    if not cmd:
        return False
    name = "mobile_bridge.py"
    return name in cmd or ("bridge" in cmd.lower() and "freeda" in cmd.lower())


def _wait_port_free(port: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pids_on_port(port):
            return True
        time.sleep(0.1)
    return False


def claim_port(port: int) -> None:
    """If a previous bridge is holding `port`, terminate it and wait for the socket to clear.

    - If the port is free, returns immediately.
    - If the holder is a previous mobile_bridge.py, sends SIGTERM, then SIGKILL after 2s,
      then waits until the socket is released.
    - If the holder is something else, refuses to kill it and exits with a clear message.
    """
    pids = _pids_on_port(port)
    pids = [p for p in pids if p != os.getpid()]
    if not pids:
        return

    _mb().log(f"Port {port} is held by PID(s): {pids}")

    bridge_pids, foreign_pids = [], []
    for pid in pids:
        cmd = _cmdline(pid)
        if _is_previous_bridge(pid):
            bridge_pids.append(pid)
            _mb().log(f"  PID {pid}: previous bridge — {cmd[:120]}")
        else:
            foreign_pids.append(pid)
            _mb().log(f"  PID {pid}: NOT a bridge — {cmd[:120] or '(no command line)'}")

    if foreign_pids:
        _mb().log(f"ERROR: port {port} is held by a non-bridge process ({foreign_pids}).")
        _mb().log("Refusing to kill it. Stop it manually and restart the bridge.")
        sys.exit(1)

    # Politely ask the previous bridge to shut down
    for pid in bridge_pids:
        try:
            os.kill(pid, signal.SIGTERM)
            _mb().log(f"Sent SIGTERM to PID {pid}")
        except ProcessLookupError:
            pass
        except PermissionError:
            _mb().log(f"No permission to signal PID {pid}; will try SIGKILL")

    if _wait_port_free(port, timeout=2.0):
        _mb().log(f"Port {port} released cleanly.")
        return

    # Escalate
    for pid in bridge_pids:
        try:
            os.kill(pid, signal.SIGKILL)
            _mb().log(f"Sent SIGKILL to PID {pid}")
        except ProcessLookupError:
            pass
        except PermissionError:
            _mb().log(f"No permission to SIGKILL PID {pid}")

    if _wait_port_free(port, timeout=3.0):
        _mb().log(f"Port {port} released after SIGKILL.")
        return

    _mb().log(f"ERROR: port {port} is still in use after killing the previous bridge.")
    _mb().log("Check with:  lsof -nP -iTCP:%d -sTCP:LISTEN" % port)
    sys.exit(1)



