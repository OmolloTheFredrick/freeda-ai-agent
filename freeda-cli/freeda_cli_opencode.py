"""Manage the OpenCode server Freeda runs for code mode and the Projects tab.

`opencode serve` exposes OpenCode's JSON API on a loopback port that Freeda
owns, so its lifetime follows Freeda's own: ``freeda power up`` starts it,
``freeda power down`` stops it, and ``freeda wake`` makes sure it is up before
launching the orb.

OpenCode's *background service* (``opencode service``, started by the OpenCode
desktop app) is a different process on a dynamic port and is deliberately left
alone. Freeda's own server records its PID, port and shared password in
``~/.freeda/opencode.json`` so the orb can authenticate to it; the password is
handed to the orb as ``FREEDA_OPENCODE_PASSWORD`` so it never leaks into
OpenCode's own ``OPENCODE_SERVER_PASSWORD`` handling.
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

from freeda_cli_config import (
    OPENCODE_DEFAULT_HOST, OPENCODE_DEFAULT_PORT, OPENCODE_STATE_PATH,
    load_config,
)
from freeda_cli_utils import (
    find_bin, format_host_port, listener_pids, looks_like_opencode_process,
    pid_alive, port_listening, wait_for_port,
)

# Environment variables the user can set to pin the password.
_PASSWORD_ENV = ("OPENCODE_SERVER_PASSWORD", "FREEDA_OPENCODE_PASSWORD")

# How long to wait for a fresh `opencode serve` to accept connections.
_START_TIMEOUT = 25.0


# ---------------------------------------------------------------------------
# Binary + settings
# ---------------------------------------------------------------------------
def detect_opencode() -> Path | None:
    """Locate the opencode CLI, tolerating the minimal PATH of a GUI launch."""
    return find_bin(
        ["opencode"],
        extra_paths=[
            Path.home() / ".local" / "bin" / "opencode",
            Path("/opt/homebrew/bin/opencode"),
            Path("/usr/local/bin/opencode"),
        ],
    )


def is_enabled(cfg: dict | None = None) -> bool:
    cfg = cfg if cfg is not None else load_config()
    return bool(cfg.get("opencode", True))


def server_address(cfg: dict | None = None) -> tuple[str, int]:
    """Loopback host and port for the managed server."""
    cfg = cfg if cfg is not None else load_config()
    host = str(cfg.get("opencode_host") or cfg.get("host") or OPENCODE_DEFAULT_HOST)
    port = int(cfg.get("opencode_port") or OPENCODE_DEFAULT_PORT)
    return host, port


# ---------------------------------------------------------------------------
# Recorded state (~/.freeda/opencode.json)
# ---------------------------------------------------------------------------
def _load() -> dict:
    try:
        data = json.loads(OPENCODE_STATE_PATH.read_text())
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not read {OPENCODE_STATE_PATH}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def _save(host: str, port: int, pid: int | None, password: str) -> None:
    OPENCODE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    OPENCODE_STATE_PATH.write_text(json.dumps(
        {"host": host, "port": port, "pid": pid, "password": password}, indent=2,
    ))
    # The file holds the server's shared password; keep it owner-only.
    try:
        os.chmod(OPENCODE_STATE_PATH, 0o600)
    except OSError:
        pass


def _clear() -> None:
    try:
        OPENCODE_STATE_PATH.unlink()
    except FileNotFoundError:
        pass


def _saved_password() -> str:
    password = _load().get("password")
    return password if isinstance(password, str) else ""


def _new_password() -> str:
    for key in _PASSWORD_ENV:
        value = os.environ.get(key)
        if value:
            return value
    return secrets.token_urlsafe(32)


def server_env() -> dict[str, str]:
    """Environment that points a Freeda child at the managed server, if any."""
    state = _load()
    port = state.get("port")
    if not port:
        return {}
    try:
        port = int(port)
    except (TypeError, ValueError):
        return {}
    host = str(state.get("host") or OPENCODE_DEFAULT_HOST)
    env = {"FREEDA_OPENCODE_SERVER_URL": f"http://{format_host_port(host, port)}"}
    password = state.get("password")
    if isinstance(password, str) and password:
        env["FREEDA_OPENCODE_PASSWORD"] = password
    return env


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------
def start(cfg: dict | None = None) -> int:
    """Start `opencode serve` when it is not already up. 0 means it is up."""
    cfg = cfg if cfg is not None else load_config()
    if not is_enabled(cfg):
        print("• opencode server disabled in config; the Projects tab will use "
              "OpenCode's background service.")
        return 0

    binary = detect_opencode()
    if not binary:
        print("• opencode CLI not found; skipping its server. The Projects tab "
              "will use OpenCode's background service.")
        return 0

    host, port = server_address(cfg)

    if port_listening(port, host):
        pids = listener_pids(port)
        pid = pids[0] if len(pids) == 1 else None
        if pid and looks_like_opencode_process(pid):
            # Reuse the password we generated when we started it, if we did.
            saved = _load()
            password = saved.get("password") if saved.get("pid") == pid else ""
            password = password if isinstance(password, str) else ""
            _save(host, port, pid, password)
            print(f"✓ opencode serve already listening at "
                  f"http://{format_host_port(host, port)}  (pid {pid})")
            return 0
        _clear()
        print(f"⚠ {format_host_port(host, port)} is already in use by another "
              f"process; not starting opencode serve.", file=sys.stderr)
        return 1

    password = _saved_password() or _new_password()
    cmd = [str(binary), "serve", "--hostname", host, "--port", str(port)]
    print(f"→ Starting opencode serve on port {port}...")
    env = os.environ.copy()
    env["OPENCODE_SERVER_PASSWORD"] = password
    try:
        proc = subprocess.Popen(
            cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        print(f"✗ Could not start opencode serve: {exc}", file=sys.stderr)
        return 1

    if wait_for_port(port, host, process=proc, timeout=_START_TIMEOUT):
        _save(host, port, proc.pid, password)
        print(f"✓ opencode serve up at http://{format_host_port(host, port)}  "
              f"(pid {proc.pid})")
        return 0

    try:
        proc.terminate()
    except OSError:
        pass
    print(f"✗ opencode serve did not come up. Re-run manually:\n  {' '.join(cmd)}",
          file=sys.stderr)
    return 1


def ensure(cfg: dict | None = None) -> dict[str, str]:
    """Ensure the server is up, then return the env for the orb."""
    start(cfg)
    return server_env()


def stop(cfg: dict | None = None) -> int:
    """Stop the managed `opencode serve`, leaving unrelated listeners alone."""
    cfg = cfg if cfg is not None else load_config()
    if not is_enabled(cfg):
        return 0

    state = _load()
    host = str(state.get("host") or cfg.get("opencode_host") or cfg.get("host")
               or OPENCODE_DEFAULT_HOST)
    port = state.get("port") or cfg.get("opencode_port") or OPENCODE_DEFAULT_PORT
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = OPENCODE_DEFAULT_PORT

    if not port_listening(port, host):
        if state:
            _clear()
            print(f"• opencode serve was not running on {format_host_port(host, port)}")
        return 0

    pid = state.get("pid")
    try:
        pid = int(pid) if pid else None
    except (TypeError, ValueError):
        pid = None
    if pid and not pid_alive(pid):
        pid = None
    if not pid:
        candidates = [p for p in listener_pids(port) if looks_like_opencode_process(p)]
        pid = candidates[0] if len(candidates) == 1 else None

    if not pid or not looks_like_opencode_process(pid):
        print(f"⚠ Port {port} is owned by another process; leaving it running.",
              file=sys.stderr)
        return 1

    print(f"→ Stopping opencode serve (pid {pid})...")
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        print(f"✗ Failed to signal pid {pid}: {exc}", file=sys.stderr)
        return 1
    # A process we started is reaped by launchd once the CLI exits; treat the
    # port going quiet as success too, so a lingering zombie is not mistaken
    # for a live server.
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not pid_alive(pid) or not port_listening(port, host):
            break
        time.sleep(0.25)
    if pid_alive(pid) and port_listening(port, host):
        print("→ Server still up, sending SIGKILL...")
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    _clear()
    if port_listening(port, host):
        print(f"⚠ opencode serve is still listening on {format_host_port(host, port)}.",
              file=sys.stderr)
        return 1
    print(f"✓ opencode serve stopped  (pid {pid})")
    return 0
