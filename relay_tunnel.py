"""Keep a Cloudflare quick tunnel pointed at the movie relay.

A movie link is served by the relay in ``movie_providers`` (a LAN IP plus a
port). Off the Mac's own Wi-Fi that address is unreachable, so this supervisor
runs ``cloudflared`` in front of the local port; the relay then hands out the
tunnel's ``https://*.trycloudflare.com`` URL instead (see ``relay_config``).

The quick tunnel's URL changes on every run, so the supervisor writes the
current one to ``<home>/relay_base_url`` for the relay to pick up on the next
link — no bridge restart needed. It also pins the relay port
(``<home>/relay_port``) so the tunnel has a stable target.

Run it under launchd (``com.freeda.relay-tunnel``) or directly:

    .venv/bin/python relay_tunnel.py
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time

import relay_config

DEFAULT_PORT = 58235
BINARY_CANDIDATES = ("cloudflared", "/opt/homebrew/bin/cloudflared",
                     "/usr/local/bin/cloudflared")
URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com")
_stop = False


def find_cloudflared() -> str:
    """Locate the cloudflared binary (launchd hands a minimal PATH)."""
    for cand in BINARY_CANDIDATES:
        if "/" in cand:
            if os.access(cand, os.X_OK):
                return cand
        else:
            found = shutil.which(cand)
            if found:
                return found
    raise SystemExit("cloudflared not found; install it with: brew install cloudflared")


def _handle(signum: object, frame: object) -> None:
    global _stop
    _stop = True


def _published_url(proc: subprocess.Popen) -> str:
    """Drain cloudflared's stderr, returning once it prints its public URL."""
    assert proc.stderr is not None
    for line in proc.stderr:
        if _stop:
            return ""
        match = URL_RE.search(line)
        if match:
            return match.group(0)
    return ""


def run_once(binary: str, port: int) -> None:
    """Run one quick tunnel until it exits, publishing and clearing its URL."""
    proc = subprocess.Popen(
        [binary, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        url = _published_url(proc)
        if url:
            relay_config.set_public_base(url)
            print(f"relay tunnel: {url} -> http://127.0.0.1:{port}", flush=True)
        proc.wait()
    finally:
        relay_config.set_public_base("")
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    binary = find_cloudflared()
    port = relay_config.pinned_port() or DEFAULT_PORT
    relay_config.set_pinned_port(port)
    print(f"relay tunnel: forwarding to port {port}", flush=True)
    while not _stop:
        try:
            run_once(binary, port)
        except Exception as exc:  # noqa: BLE001 - keep the tunnel alive
            print(f"relay tunnel error: {exc}", file=sys.stderr, flush=True)
        if _stop:
            break
        time.sleep(3)
    relay_config.set_public_base("")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
