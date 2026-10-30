#!/usr/bin/env python3
"""Play a Nairobi radio station on the Freeda Radio widget on an Android TV.

Flow:
  1. Resolve the station's stream URL.
  2. Either hand the TV the public stream URL directly (default), or relay it
     through a local ffmpeg MP3 server on the LAN (``--relay``).
  3. Wake the TV app with a ``freedaradio://play?...`` deep link over adb; the
     app shows a mini-player widget and starts the stream.

Examples:
    python radio.py                 # Kiss 100, played straight from the source
    python radio.py nrg             # NRG Radio
    python radio.py kiss --relay    # relay through this Mac with ffmpeg
    python radio.py --tv 192.168.1.5:5555 kiss
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlencode

# Must match SCHEME / TARGET_PACKAGE in the TV app (withTransparentActivity.js,
# app.json).
SCHEME = "freedaradio"
TARGET_PACKAGE = "com.fredomollo.radiowidget"

STREAMS = {
    "kiss": "https://kiss100fm-atunwadigital.streamguys1.com/kiss100fm",
    "nrg": "https://uksouth.streaming.broadcast.radio/nrg",
}
STATION_LABELS = {
    "kiss": "Kiss 100 (100.3 FM Nairobi)",
    "nrg": "NRG Radio (97.1 FM Nairobi)",
}
DEFAULT_STATION = "kiss"

# Overridable with environment variables.
TV_ADDRESS = os.environ.get("FREEDA_TV_ADDRESS", "192.168.1.5:5555")
RELAY_PORT = int(os.environ.get("FREEDA_RELAY_PORT", "8080"))
RELAY_IP = os.environ.get("FREEDA_RELAY_IP", "").strip()


def run(cmd: list[str], timeout: int = 20):
    """Run a command, returning the CompletedProcess or None on timeout."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"  ! timed out: {' '.join(cmd)}")
        return None


def adb(args: list[str], timeout: int = 20, quiet: bool = False) -> str | None:
    """Run `adb -s <TV> <args>` and return stdout, or None on failure."""
    result = run(["adb", "-s", TV_ADDRESS, *args], timeout=timeout)
    if result is None:
        return None
    if result.returncode != 0 and not quiet:
        print(f"  ! adb: {(result.stderr or result.stdout).strip()}")
        return None
    return result.stdout.strip()


def ensure_connected() -> bool:
    print(f"Connecting to TV at {TV_ADDRESS} ...")
    run(["adb", "connect", TV_ADDRESS], timeout=15)
    devices = run(["adb", "devices"], timeout=15)
    listing = devices.stdout if devices else ""
    for line in listing.splitlines()[1:]:
        parts = line.split()
        if parts and parts[0] == TV_ADDRESS:
            if len(parts) > 1 and parts[1] == "device":
                print("  TV connected.")
                return True
            state = parts[1] if len(parts) > 1 else "unknown"
            print(f"  TV not ready ({state}). Accept the debugging prompt on the TV.")
            return False
    print("  TV not found. Check its IP and that ADB debugging is enabled.")
    return False


def app_installed() -> bool:
    out = adb(["shell", "pm", "path", TARGET_PACKAGE], quiet=True)
    return bool(out and "package:" in out)


def lan_ip() -> str:
    """Best-effort LAN address of this Mac (for the relay)."""
    if RELAY_IP:
        return RELAY_IP
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))  # no packets sent; just picks a route
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def wait_for_port(port: int, host: str = "127.0.0.1", timeout: int = 30) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.4)
            if sock.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.5)
    return False


def start_relay(stream_url: str):
    """Relay the station through a local ffmpeg MP3 server. Returns (proc, url)."""
    local_url = f"http://{lan_ip()}:{RELAY_PORT}/stream.mp3"
    print(f"Starting relay: {stream_url}")
    print(f"            ->  {local_url}")
    proc = subprocess.Popen(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "warning",
            "-re", "-i", stream_url,
            "-c:a", "libmp3lame", "-b:a", "128k",
            "-f", "mp3", "-listen", "1", "-content_type", "audio/mpeg",
            local_url,
        ]
    )
    # ffmpeg only opens the listener once the upstream is connected (~5-10s).
    if not wait_for_port(RELAY_PORT):
        print("  ! relay never started listening.")
    return proc, local_url


def deep_link(stream_url: str, station: str) -> str:
    query = urlencode(
        {
            "url": stream_url,
            "station": station,
            "label": STATION_LABELS.get(station, station),
        }
    )
    return f"{SCHEME}://play?{query}"


def send_to_tv(link: str) -> bool:
    print("Sending the station to the TV ...")
    # Pass the whole am command as one string so the device shell sees the
    # URL already quoted (the link contains '&').
    command = (
        "am start -W "
        f"-a android.intent.action.VIEW -d '{link}' -p {TARGET_PACKAGE}"
    )
    out = adb(["shell", command], timeout=30)
    if out is None:
        return False
    if "Error" in out or "Exception" in out:
        print(f"  TV reported an error:\n{out}")
        return False
    print("  Widget launched.")
    return True


def main() -> None:
    global TV_ADDRESS

    parser = argparse.ArgumentParser(description="Play a radio station on the Freeda Radio TV widget.")
    parser.add_argument("station", nargs="?", default=DEFAULT_STATION, choices=sorted(STREAMS))
    parser.add_argument(
        "--relay",
        action="store_true",
        help="relay through ffmpeg on this Mac instead of sending the public URL",
    )
    parser.add_argument("--tv", help=f"override the TV address (default {TV_ADDRESS})")
    args = parser.parse_args()

    if args.tv:
        TV_ADDRESS = args.tv

    if shutil.which("adb") is None:
        sys.exit("adb not found. Install Android Platform Tools (brew install android-platform-tools).")
    if args.relay and shutil.which("ffmpeg") is None:
        sys.exit("ffmpeg not found and --relay was requested (brew install ffmpeg).")

    stream_url = STREAMS[args.station]
    print(f"Station: {STATION_LABELS[args.station]}")

    if not ensure_connected():
        sys.exit(1)

    if not app_installed():
        print(f"\nThe Freeda Radio app ({TARGET_PACKAGE}) is not installed on the TV.")
        print("Build and install it first, then re-run this script. For example:")
        print("  cd android && ./gradlew assembleRelease")
        print(
            f"  adb -s {TV_ADDRESS} install -r "
            "android/app/build/outputs/apk/release/app-release.apk"
        )
        print("(Use the release APK: a debug APK needs a Metro dev server running.)")
        sys.exit(1)

    relay = None
    if args.relay:
        relay, stream_url = start_relay(stream_url)

    ok = send_to_tv(deep_link(stream_url, args.station))

    if relay is None:
        sys.exit(0 if ok else 1)

    print("\nRelay running. Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping relay ...")
    finally:
        relay.terminate()
        try:
            relay.wait(timeout=5)
        except subprocess.TimeoutExpired:
            relay.kill()


if __name__ == "__main__":
    main()
