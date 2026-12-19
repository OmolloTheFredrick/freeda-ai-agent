"""Keep a Cloudflare quick tunnel pointed at the movie relay.

A movie link is served by the relay in ``movie_providers`` (a LAN IP plus a
port). Off the Mac's own Wi-Fi that address is unreachable, so this supervisor
runs ``cloudflared`` in front of the local port; the relay then hands out the
tunnel's ``https://*.trycloudflare.com`` URL instead (see ``relay_config``).

The quick tunnel's URL changes on every run, so the supervisor writes the
current one to ``<home>/relay_base_url`` for the relay to pick up on the next
link — no bridge restart needed. It also pins the relay port
(``<home>/relay_port``) so the tunnel has a stable target. When cloudflared
exits or never prints a URL, it is restarted, and the published URL is cleared
while no tunnel is up so new links fall back to the LAN instead of a dead host.

Run it under launchd (``com.freeda.relay-tunnel``) or directly:

    .venv/bin/python relay_tunnel.py

A quick tunnel is not permanent: the host changes whenever cloudflared restarts
(a reboot, a crash), so links handed out before then stop working until they are
regenerated. A named tunnel would fix that, but needs a Cloudflare domain.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from freeda_app.runtime import relay_config

DEFAULT_PORT = 58235
BINARY_CANDIDATES = ("cloudflared", "/opt/homebrew/bin/cloudflared",
                     "/usr/local/bin/cloudflared")
URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com")
# How long to wait for cloudflared to announce its URL before giving up on it.
URL_TIMEOUT = 90.0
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


def run_once(binary: str, port: int, url_timeout: float = URL_TIMEOUT) -> str:
    """Run one quick tunnel until it exits; publish its URL while it lives.

    A reader thread drains stderr for the whole run — cloudflared logs
    continuously, and leaving the pipe unread would eventually block it — and
    publishes the URL as soon as it appears. The published URL is cleared once
    the tunnel is gone, so no handed-out link points at a dead host.
    """
    proc = subprocess.Popen(
        [binary, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    published: list[str] = []

    def drain() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            if published:
                continue
            match = URL_RE.search(line)
            if match:
                published.append(match.group(0))
                relay_config.set_public_base(published[0])
                print(f"relay tunnel: {published[0]} -> http://127.0.0.1:{port}",
                      flush=True)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        deadline = time.monotonic() + url_timeout
        while proc.poll() is None and not _stop:
            if not published and time.monotonic() > deadline:
                print("relay tunnel: cloudflared printed no URL in "
                      f"{url_timeout:.0f}s; restarting it", file=sys.stderr, flush=True)
                break
            time.sleep(0.5)
    finally:
        relay_config.set_public_base("")
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        reader.join(timeout=2)
    return published[0] if published else ""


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
