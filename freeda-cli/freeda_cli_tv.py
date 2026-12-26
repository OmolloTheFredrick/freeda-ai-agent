"""`freeda tv` — push radio, music and video to the Freeda TV app.

The Freeda TV app (``freeda-tv``) is an Expo/React Native Android TV app with a
transparent overlay activity. Each player has its own deep-link scheme:

    freedaradio://play?url=...
    freedamusic://play?url=...&label=...&artist=...&thumb=...
    freedavideo://play?url=...&audio=...&label=...&hls=1

This module builds those links, wakes the TV over adb, and (for music/video)
resolves a search query to a playable stream through the project's ``.venv``
(yt-dlp lives there, not in the CLI's pipx environment).

    freeda tv status                 # is the TV reachable and the app installed?
    freeda tv state [--json]         # is it on, awake and in use right now?
    freeda tv install                # adb install the latest release APK
    freeda tv radio kiss             # play a station
    freeda tv music "lofi beats"     # search and play music
    freeda tv video "big buck bunny" # search and play video
    freeda tv stop                   # close whatever the overlay is playing

`freeda radio <station> tv`, `freeda music <query> tv`, and
`freeda video <query> tv` route here too.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from freeda_cli_utils import find_bin

SCHEME_BY_KIND = {
    "radio": "freedaradio",
    "music": "freedamusic",
    "video": "freedavideo",
}
TARGET_PACKAGE = "com.fredomollo.radiowidget"
DEFAULT_ADDRESS = "192.168.1.5:5555"
TV_WORDS = {"tv", "television"}

_RESOLVE_TIMEOUT = 180


# ---------------------------------------------------------------------------
# Locating the tools and the app
# ---------------------------------------------------------------------------
def tv_address() -> str:
    """The TV's adb address (``host:port`` or a USB serial)."""
    return (os.environ.get("FREEDA_TV_ADDRESS") or DEFAULT_ADDRESS).strip()


def find_adb() -> Path | None:
    extra = [
        Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb",
        Path("/opt/homebrew/bin/adb"),
        Path("/usr/local/bin/adb"),
    ]
    return find_bin(["adb"], extra)


def find_root() -> Path | None:
    """The repository root (the directory holding ``media_player.py``)."""
    candidates: list[Path] = []
    for env_key in ("FREEDA_ROOT",):
        root = os.environ.get(env_key)
        if root:
            candidates.append(Path(root))
    app_path = os.environ.get("FREEDA_APP_PATH")
    if app_path:
        candidates.append(Path(app_path).resolve().parent)
    here = Path(__file__).resolve()
    candidates += [Path.cwd(), here.parent.parent]
    for parent in Path.cwd().resolve().parents:
        candidates.append(parent)
    for candidate in candidates:
        if (candidate / "media_player.py").is_file():
            return candidate
        if (candidate / "app" / "freeda_app" / "surfaces" / "media_player.py").is_file():
            return candidate
    return None


def find_apk() -> Path | None:
    env_path = os.environ.get("FREEDA_TV_APK")
    if env_path:
        return Path(env_path)
    root = find_root() or Path.cwd()
    return root / "freeda-tv" / "android" / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"


def find_python(root: Path | None = None) -> Path | None:
    """An interpreter with yt-dlp (the project ``.venv``)."""
    candidates: list[Path] = []
    env_path = os.environ.get("FREEDA_PYTHON")
    if env_path:
        candidates.append(Path(env_path))
    base = root or find_root()
    if base is not None:
        candidates += [base / ".venv" / "bin" / "python", base / ".venv" / "bin" / "python3"]
    found = find_bin(["python3", "python"])
    if found:
        candidates.append(found)
    candidates.append(Path(sys.executable))
    for candidate in candidates:
        if candidate.is_file() and _has_ytdlp(candidate):
            return candidate
    return None


def _has_ytdlp(python: Path) -> bool:
    try:
        result = subprocess.run(
            [str(python), "-c", "import yt_dlp"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


# ---------------------------------------------------------------------------
# adb
# ---------------------------------------------------------------------------
def _run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _adb_raw(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess | None:
    adb = find_adb()
    if adb is None:
        return None
    return _run([str(adb), *args], timeout=timeout)


def adb(args: list[str], address: str | None = None, timeout: int = 20,
        quiet: bool = False) -> str | None:
    """Run ``adb -s <address> <args>`` and return stdout, or None on failure."""
    target = address or tv_address()
    result = _adb_raw(["-s", target, *args], timeout=timeout)
    if result is None:
        if not quiet:
            print("  ! adb timed out or could not be started.", file=sys.stderr)
        return None
    if result.returncode != 0:
        if not quiet:
            message = (result.stderr or result.stdout).strip()
            if message:
                print(f"  ! adb: {message}", file=sys.stderr)
        return None
    return result.stdout.strip()


def _address_candidates() -> list[str]:
    """Addresses to try, in order. An explicit env var wins outright."""
    override = (os.environ.get("FREEDA_TV_ADDRESS") or "").strip()
    if override:
        return [override]
    # ``Android.local`` is the mDNS name most Android TV boxes advertise; it
    # tracks a DHCP address change, so prefer it over the documented default.
    return ["Android.local:5555", DEFAULT_ADDRESS]


def ensure_connected(quiet: bool = False) -> str | None:
    """Connect to the TV and return its working address, or None."""
    if find_adb() is None:
        print("✗ adb not found. Install Android Platform Tools "
              "(brew install android-platform-tools).", file=sys.stderr)
        return None

    for address in _address_candidates():
        if not quiet:
            print(f"Connecting to TV at {address} ...")
        if ":" in address:
            _adb_raw(["connect", address], timeout=15)

        state = _adb_raw(["-s", address, "get-state"], timeout=10)
        if state is not None and state.returncode == 0 and state.stdout.strip() == "device":
            if not quiet:
                print("  TV connected.")
            return address

        detail = ((state.stderr or state.stdout).strip() if state is not None else "")
        if "unauthorized" in detail.lower() and not quiet:
            print("  TV not ready (unauthorized). Accept the debugging prompt on the TV.")
            return None

    if not quiet:
        print(f"✗ TV not reachable ({', '.join(_address_candidates())}).", file=sys.stderr)
        print("  • make sure the TV is on and reachable from this Mac", file=sys.stderr)
        print("  • enable ADB debugging on the TV "
              "(Settings → Device Preferences → About → tap Build 7×)", file=sys.stderr)
        print("  • or set FREEDA_TV_ADDRESS=<ip:5555>", file=sys.stderr)
    return None


def app_installed(address: str | None = None) -> bool:
    out = adb(["shell", "pm", "path", TARGET_PACKAGE], address=address, quiet=True)
    return bool(out and "package:" in out)


def install_apk(apk: Path | None = None) -> int:
    """Install (or update) the Freeda TV release APK."""
    address = ensure_connected()
    if address is None:
        return 1
    path = apk or find_apk()
    if path is None or not path.is_file():
        print("✗ No release APK found.", file=sys.stderr)
        _print_build_help(path)
        return 1
    size_mb = path.stat().st_size / (1024 * 1024)
    print(f"Installing {path.name} ({size_mb:.0f} MB) on the TV ...")
    result = _adb_raw(["-s", address, "install", "-r", str(path)], timeout=300)
    if result is None:
        print("✗ adb install timed out.", file=sys.stderr)
        return 1
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0 or "Success" not in output:
        print("✗ Install failed:", file=sys.stderr)
        print(output.strip(), file=sys.stderr)
        return 1
    print("✓ Freeda TV installed.")
    return 0


def _print_build_help(apk: Path | None) -> None:
    root = find_root() or Path.cwd()
    print("  Build it first:", file=sys.stderr)
    print(f"    cd {root / 'freeda-tv'}", file=sys.stderr)
    print("    npm run prebuild", file=sys.stderr)
    print("    export JAVA_HOME=/opt/homebrew/opt/openjdk@17", file=sys.stderr)
    print("    export ANDROID_HOME=$HOME/Library/Android/sdk", file=sys.stderr)
    print("    (cd android && ./gradlew assembleRelease)", file=sys.stderr)
    if apk is not None:
        print(f"  Expected: {apk}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Deep links
# ---------------------------------------------------------------------------
def build_link(kind: str, url: str = "", label: str = "", **extra: str) -> str:
    scheme = SCHEME_BY_KIND.get(kind)
    if scheme is None:
        raise ValueError(f"unknown media kind {kind!r}")
    from urllib.parse import urlencode

    params: dict[str, str] = {"url": url, "label": label}
    for key, value in extra.items():
        if value is True:
            params[key] = "1"
        elif value not in ("", None, False):
            params[key] = str(value)
    return f"{scheme}://play?{urlencode(params)}"


def stop_link(kind: str = "radio") -> str:
    scheme = SCHEME_BY_KIND.get(kind) or SCHEME_BY_KIND["radio"]
    return f"{scheme}://stop"


def _tv_state(target: str) -> tuple[bool, bool, bool, bool] | None:
    """Probe the panel before touching it.

    Returns ``(needs_wake, dreaming, overlay_open, app_running)`` or ``None``
    when the probe itself fails.
    """
    probe = (
        "dumpsys power | grep -E 'mWakefulness=|Display Power'; "
        "echo __TV__; "
        "dumpsys activity activities | grep -E 'mResumedActivity|radiowidget'"
    )
    result = _adb_raw(["-s", target, "shell", probe], timeout=20)
    if result is None or result.returncode != 0:
        return None
    power, _, activities = (result.stdout or "").partition("__TV__")
    awake = "mWakefulness=Awake" in power and "state=ON" in power
    resumed = ""
    for line in activities.splitlines():
        if "ResumedActivity" in line:
            resumed = line
            break
    dreaming = "DreamActivity" in resumed or "dreamx" in resumed
    return (
        not awake or dreaming,
        dreaming,
        "radiowidget/.MainActivity" in activities,
        "radiowidget" in activities,
    )


# ---------------------------------------------------------------------------
# Observing the TV: powered, awake and in use?
# ---------------------------------------------------------------------------
# A remote press is the only thing Android counts as "user activity", so a
# playing video must be judged separately (does the playback position move?).
IDLE_AFTER_SECONDS = 300.0

_PACKAGE_LABELS = {
    "com.google.android.youtube.tv": "YouTube",
    "com.google.android.youtube": "YouTube",
    "com.fredomollo.radiowidget": "Freeda TV",
    "com.netflix.ninja": "Netflix",
    "com.amazon.amazonvideo.livingroom": "Prime Video",
    "com.spotify.tv.android": "Spotify",
    "com.android.tv.settings": "Settings",
    "com.google.android.tvlauncher": "the TV home screen",
    "com.google.android.apps.tv.launcherx": "the TV home screen",
    "com.android.systemui": "the system screen",
}

def send_link(link: str, address: str | None = None, *, restart: bool = True) -> int:
    """Deliver a deep link to the transparent overlay activity."""
    target = address or ensure_connected()
    if target is None:
        return 1
    if not app_installed(target):
        print(f"✗ The Freeda TV app ({TARGET_PACKAGE}) is not installed on the TV.",
              file=sys.stderr)
        apk = find_apk()
        if apk is not None and apk.is_file():
            print("  Install it with:  freeda tv install", file=sys.stderr)
        else:
            _print_build_help(apk)
        return 1

    force_start = restart
    if restart:
        # Check first: waking and restarting a TV that is already awake and
        # playing is disruptive.
        needs_wake, dreaming, overlay_open, app_running = _tv_state(target) or (
            True, False, False, True,
        )
        if needs_wake:
            _adb_raw(["-s", target, "shell", "input keyevent KEYCODE_WAKEUP"],
                     timeout=10)
            if dreaming:
                # Ambient mode keeps the screen while the panel reports Awake;
                # HOME is what actually ends the dream.
                _adb_raw(["-s", target, "shell", "input keyevent KEYCODE_HOME"],
                         timeout=10)
            time.sleep(1.0)
        # A warm process receives a new deep link through `onNewIntent` only
        # while the overlay activity still exists. If the process is up but the
        # overlay was destroyed (e.g. only the launcher is running), the URL is
        # lost, so restart the app for this link.
        force_start = app_running and not overlay_open

    # One string so the device shell sees the URL quoted (it contains '&').
    # No -W: the overlay is a transparent singleTask activity and never reports
    # a "fully drawn" result, so `am start -W` exits 255 on this TV even though
    # the intent is delivered.
    flags = "-S " if force_start else ""
    command = (
        f"am start {flags}-a android.intent.action.VIEW "
        f"-d {shlex.quote(link)} -p {TARGET_PACKAGE}"
    )
    result = _adb_raw(["-s", target, "shell", command], timeout=30)
    if result is None:
        print("  ! adb timed out or could not be started.", file=sys.stderr)
        return 1
    out = ((result.stdout or "") + (result.stderr or "")).strip()
    low = out.lower()
    if "error:" in low or "exception" in low:
        print(f"✗ The TV could not open the player:\n{out}", file=sys.stderr)
        return 1
    if result.returncode != 0 and "starting:" not in low:
        if out:
            print(f"  ! adb: {out}", file=sys.stderr)
        return 1
    print("✓ Sent to the TV.")
    return 0


def play(kind: str, url: str, label: str, *, subtitle: str = "",
         thumb: str = "", audio_url: str = "", hls: bool = False,
         station: str = "", target: str = "") -> int:
    """Play one item on the TV."""
    extra: dict[str, str] = {}
    if kind == "radio":
        extra["station"] = station or label
    else:
        if subtitle:
            extra["artist" if kind == "music" else "channel"] = subtitle
        if target:
            extra["target"] = target
        if thumb:
            extra["thumb"] = thumb
        if audio_url:
            extra["audio"] = audio_url
        if hls:
            extra["hls"] = "1"
    link = build_link(kind, url, label, **extra)
    print(f"→ {label}")
    return send_link(link)


def stop(kind: str | None = None) -> int:
    link = stop_link(kind or "radio")
    print("Stopping the TV player ...")
    return send_link(link, restart=False)


# Optional leading mode words are meaningless on a TV, so drop them.
_TV_MODE_WORDS = {"full", "mini", "--mini", "-m"}


def parse_tv_words(words: list[str]) -> tuple[str, str]:
    """Return ``(first-word, target)`` after dropping a leading full/mini mode."""
    cleaned = [str(word).strip() for word in words if str(word).strip()]
    if cleaned and cleaned[0].lower() in _TV_MODE_WORDS:
        cleaned = cleaned[1:]
    first = cleaned[0].lower() if cleaned else ""
    return first, " ".join(cleaned).strip()


# ---------------------------------------------------------------------------
# Resolving music/video queries to a stream
# ---------------------------------------------------------------------------
_RESOLVE_SCRIPT = r"""
import json, sys
root, kind, target = sys.argv[1:4]
sys.path.insert(0, root)
from freeda_app.surfaces.media_player import HUB

page = target
if not target.lower().startswith(("http://", "https://")):
    hits = HUB.res.search(target, 1)
    if not hits:
        print(json.dumps({"error": "No search results for %r" % target}))
        raise SystemExit(0)
    page = hits[0]["url"]

data = HUB.res.resolve_tv_audio(page) if kind == "music" else HUB.res.resolve_tv_video(page)
data["pageUrl"] = data.get("pageUrl") or page
print(json.dumps(data))
"""


def resolve_media(kind: str, target: str) -> dict:
    """Resolve a query or URL to a playable stream using the project venv."""
    root = find_root()
    if root is None:
        print("✗ Could not find the Freeda workspace (media_player.py).", file=sys.stderr)
        print("  Set FREEDA_ROOT to the repository directory.", file=sys.stderr)
        return {}
    python = find_python(root)
    if python is None:
        print("✗ No Python with yt-dlp was found.", file=sys.stderr)
        print(f"  Install it in {root / '.venv'} (pip install yt-dlp),", file=sys.stderr)
        print("  or set FREEDA_PYTHON=/path/to/python.", file=sys.stderr)
        return {}

    print(f"→ Resolving {kind}: {target}")
    result = subprocess.run(
        [str(python), "-c", _RESOLVE_SCRIPT, str(root), kind, target],
        capture_output=True,
        text=True,
        timeout=_RESOLVE_TIMEOUT,
        check=False,
    )
    payload = (result.stdout or "").strip()
    try:
        data = json.loads(payload.splitlines()[-1])
    except (ValueError, IndexError):
        print("✗ Could not resolve that media.", file=sys.stderr)
        tail = (result.stderr or payload).strip().splitlines()[-6:]
        for line in tail:
            print(f"  │ {line}", file=sys.stderr)
        return {}
    if data.get("error"):
        print(f"✗ {data['error']}", file=sys.stderr)
        return {}
    return data


def _is_hls(url: str) -> bool:
    low = (url or "").lower()
    return ".m3u8" in low or "hls_playlist" in low or "manifest/hls" in low


def play_target(kind: str, target: str) -> int:
    """Resolve and play a music/video search or URL on the TV."""
    if not target.strip():
        print(f"✗ Tell me what to play: freeda {kind} \"<search or URL>\" tv", file=sys.stderr)
        return 2
    data = resolve_media(kind, target)
    if not data.get("url"):
        return 1
    if kind == "music":
        return play(
            "music",
            data["url"],
            data.get("title") or target,
            subtitle=data.get("artist") or data.get("album") or "",
            thumb=data.get("thumb") or "",
            target=data.get("pageUrl") or target,
        )
    return play(
        "video",
        data["url"],
        data.get("title") or target,
        subtitle=data.get("channel") or data.get("resolution") or "",
        thumb=data.get("thumb") or "",
        audio_url=data.get("audio") or "",
        hls=bool(data.get("hls")) or _is_hls(data.get("url") or ""),
        target=data.get("pageUrl") or target,
    )


def play_radio(station: str | None) -> int:
    """Play a station from ``freeda-tv/radio_local.py`` on the TV."""
    try:
        from freeda_cli_radio import _table
    except Exception as exc:  # noqa: BLE001
        print(f"✗ Could not load the radio station table: {exc}", file=sys.stderr)
        return 1
    table = _table()
    streams: dict[str, str] = table.get("streams", {})
    labels: dict[str, str] = table.get("labels", {})
    if not streams:
        print("✗ Could not find the radio station table (freeda-tv/radio_local.py).",
              file=sys.stderr)
        return 1
    key = (station or table.get("default") or next(iter(streams))).strip().lower()
    if key not in streams:
        print(f"✗ Unknown station '{key}'. Choose one of: {', '.join(streams)}",
              file=sys.stderr)
        return 2
    return play(
        "radio",
        streams[key],
        labels.get(key) or key,
        station=key,
    )


# ---------------------------------------------------------------------------
# `freeda tv`
# ---------------------------------------------------------------------------
def print_status() -> int:
    print("⚡ Freeda TV")
    print("─" * 40)
    print(f"  address: {', '.join(_address_candidates())}")
    print(f"  package: {TARGET_PACKAGE}")
    apk = find_apk()
    if apk is not None and apk.is_file():
        print(f"  apk:     {apk} ({apk.stat().st_size / (1024 * 1024):.0f} MB)")
    else:
        print("  apk:     not built")
    print(f"  adb:     {find_adb() or 'not found'}")

    address = ensure_connected(quiet=True)
    if address is None:
        print("  state:   unreachable")
        return 1
    print("  state:   connected")
    if app_installed(address):
        print("  app:     installed")
        return 0
    print("  app:     NOT installed (run `freeda tv install`)")
    return 1


def _facade():
    """This module as a module object: internal calls to the probe leaf's
    re-exported names resolve through the facade so tests that monkeypatch
    them (``tv_state``, ``state_text``) keep working, and the leaf itself is
    imported lazily via PEP 562 — it imports the adb helpers back from this
    module, so a top-level import would circularly break a direct leaf import."""
    import sys
    return sys.modules[__name__]


def cmd_tv(args) -> int:
    """Entry point for ``freeda tv ...``."""
    rest = [str(token) for token in (getattr(args, "rest", None) or [])]
    action = rest[0].strip().lower() if rest else "status"

    if action in ("status", "info", "check"):
        return print_status()

    if action == "state":
        state = _facade().tv_state()
        if "--json" in rest:
            print(json.dumps(state, indent=2))
        else:
            print(_facade().state_text(state))
        return 0 if state["reachable"] else 1

    if action in ("connect", "on"):
        return 0 if ensure_connected() else 1

    if action == "install":
        return install_apk()

    if action in ("stop", "off", "close"):
        return stop()

    if action in SCHEME_BY_KIND:
        kind = action
        target = " ".join(rest[1:]).strip()
        if kind == "radio":
            return play_radio(target or None)
        return play_target(kind, target)

    if action == "play":
        if len(rest) < 2 or rest[1].lower() not in SCHEME_BY_KIND:
            print("✗ Usage: freeda tv play <radio|music|video> <station|search|URL>",
                  file=sys.stderr)
            return 2
        kind = rest[1].lower()
        target = " ".join(rest[2:]).strip()
        if kind == "radio":
            return play_radio(target or None)
        return play_target(kind, target)

    print(f"✗ Unknown tv action {action!r}.", file=sys.stderr)
    print("  Use: status, state, connect, install, stop, radio <station>, "
          "music <query>, video <query>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(prog="freeda tv")
    parser.add_argument("rest", nargs="*", default=[])
    raise SystemExit(cmd_tv(parser.parse_args()))


# Re-exported lazily (PEP 562) so callers keep using the facade's names after
# these families moved into the leaf modules — lazy because the leaves import
# helpers back from this module, and a top-level import here would circularly
# break any direct import of a leaf.
_LEAF_NAMES = {'_duration': 'freeda_cli_tv_probe', '_index_of': 'freeda_cli_tv_probe', '_media_state': 'freeda_cli_tv_probe', '_parse_sessions': 'freeda_cli_tv_probe', '_pick_session': 'freeda_cli_tv_probe', '_probe_script': 'freeda_cli_tv_probe', '_sections': 'freeda_cli_tv_probe', 'parse_state': 'freeda_cli_tv_probe', 'state_text': 'freeda_cli_tv_probe', 'tv_state': 'freeda_cli_tv_probe'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
