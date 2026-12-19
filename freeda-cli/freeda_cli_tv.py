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

_MARKER_RE = re.compile(r"__FREEDA_(HEAD|POWER|DISPLAY|WINDOW|MEDIA2?|ACTIVITY)__")


def _probe_script(sample_seconds: float) -> str:
    """One Android shell script, so the whole check is a single adb round trip."""
    media = ("dumpsys media_session | grep -E 'package=|active=|state=PlaybackState' "
             "| head -9")
    parts = [
        "echo __FREEDA_HEAD__",
        "cat /proc/uptime",
        "cat /proc/loadavg",
        "echo __FREEDA_POWER__",
        "dumpsys power | grep -E 'mWakefulness=|Display Power|mLastUserActivityTime=|mLastWakeTime='",
        "echo __FREEDA_DISPLAY__",
        "dumpsys display | grep -E 'mScreenState=|mBrightnessState=' | head -3",
        "echo __FREEDA_WINDOW__",
        "dumpsys window | grep -E 'mCurrentFocus|mFocusedApp' | head -4",
        "echo __FREEDA_MEDIA__",
        media,
    ]
    if sample_seconds > 0:
        parts += [f"sleep {sample_seconds:g}", "echo __FREEDA_MEDIA2__", media]
    parts += [
        "echo __FREEDA_ACTIVITY__",
        "dumpsys activity activities | grep -E 'mResumedActivity' | head -3",
    ]
    return "; ".join(parts)


def _sections(probe: str) -> dict[str, str]:
    """Split a probe transcript on its markers (missing sections stay empty)."""
    chunks = _MARKER_RE.split(probe or "")
    out = {"head": chunks[0]}
    for index in range(1, len(chunks) - 1, 2):
        out[chunks[index].lower()] = chunks[index + 1]
    return out


def _index_of(pattern: str, text: str, default=None):
    match = re.search(pattern, text or "", re.MULTILINE)
    return match if match else default


def _parse_sessions(text: str) -> list[dict]:
    """Media sessions from ``dumpsys media_session`` lines (package/active/state)."""
    sessions: list[dict] = []
    current: dict = {}
    for line in (text or "").splitlines():
        line = line.strip()
        match = re.match(r"package=(\S+)", line)
        if match:
            if current:
                sessions.append(current)
            current = {"package": match.group(1)}
            continue
        match = re.match(r"active=(true|false)", line)
        if match and current:
            current["active"] = match.group(1) == "true"
            continue
        match = re.search(r"state=PlaybackState \{state=(\d+), position=(-?\d+)", line)
        if match and current:
            current["state"] = int(match.group(1))
            current["position"] = int(match.group(2))
            speed = re.search(r"speed=([\d.]+)", line)
            if speed:
                current["speed"] = float(speed.group(1))
    if current:
        sessions.append(current)
    return sessions


def _pick_session(sessions: list[dict]) -> dict | None:
    """The session a viewer would hear: the active one, else any non-idle."""
    for session in sessions:
        if session.get("active") and session.get("state") is not None:
            return session
    for session in sessions:
        if session.get("state"):
            return session
    return None


def _media_state(sessions: list[dict], second: list[dict] | None,
                 sample_seconds: float) -> dict | None:
    """Describe the picked session, and whether playback is actually moving."""
    session = _pick_session(sessions)
    if session is None:
        return None
    state = session.get("state")
    position = session.get("position")
    speed = session.get("speed")
    info = {
        "package": session.get("package", ""),
        "label": _PACKAGE_LABELS.get(session.get("package", ""), session.get("package", "")),
        "state": state,
        "playing": state == 3,
        "position": position,
        "speed": speed,
        "progress_checked": False,
        "advancing": None,
        "stalled": None,
    }
    later = _pick_session(second or [])
    if (later and sample_seconds > 0 and later.get("package") == info["package"]
            and position is not None and later.get("position") is not None):
        delta = later["position"] - position
        info["progress_checked"] = True
        info["position_delta"] = delta
        info["advancing"] = bool(info["playing"] and delta >= 500)
        # A playing session with a positive speed that does not advance is stuck.
        info["stalled"] = bool(info["playing"] and (speed or 0) > 0 and delta < 500)
    return info


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 5400:
        return f"{seconds // 60}m"
    hours, rest = divmod(seconds, 3600)
    return f"{hours}h {rest // 60}m"


def parse_state(probe: str, *, address: str = "", reachable: bool = True,
                probe_ok: bool = True, sample_seconds: float = 0.0,
                checked_at: float | None = None) -> dict:
    """Turn a probe transcript into the TV's state (pure; no adb)."""
    state: dict = {
        "reachable": reachable,
        "probe_ok": probe_ok,
        "address": address,
        "checked_at": checked_at if checked_at is not None else time.time(),
        "sample_seconds": sample_seconds,
        "power": None,
        "screen": None,
        "brightness": None,
        "dreaming": False,
        "last_input_seconds": None,
        "awake_for_seconds": None,
        "foreground": None,
        "media": None,
        "load": None,
        "verdict": "off_or_unreachable",
        "notes": [],
    }

    if not reachable:
        state["notes"].append(
            "no adb device answered; the panel itself is not observable from the box")
        return state

    sections = _sections(probe)
    head = sections.get("head", "")
    uptime_ms = None
    numbers = re.search(r"([\d.]+)\s+[\d.]+", head)
    if numbers:
        uptime_ms = float(numbers.group(1)) * 1000
    load = re.search(r"([\d.]+)\s+[\d.]+\s+[\d.]+", head.splitlines()[-1] if head.strip() else "")
    if load:
        state["load"] = float(load.group(1))

    power_text = sections.get("power", "")
    match = _index_of(r"mWakefulness=(\w+)", power_text)
    if match:
        state["power"] = match.group(1).lower()
    match = _index_of(r"Display Power: state=(\w+)", power_text)
    if match:
        state["screen"] = match.group(1).lower()
    match = _index_of(r"mLastWakeTime=(\d+)", power_text)
    if match and uptime_ms is not None:
        state["awake_for_seconds"] = max(0.0, (uptime_ms - int(match.group(1))) / 1000)
    match = _index_of(r"^[ \t]*mLastUserActivityTime=(\d+)(?: \((\d+) ms ago\))?",
                      power_text)
    if match:
        if match.group(2):
            state["last_input_seconds"] = int(match.group(2)) / 1000
        elif uptime_ms is not None:
            state["last_input_seconds"] = max(0.0, (uptime_ms - int(match.group(1))) / 1000)

    display_text = sections.get("display", "")
    match = _index_of(r"mScreenState=(\w+)", display_text)
    if match:
        state["screen"] = match.group(1).lower()
    match = _index_of(r"mBrightnessState=([\d.]+)", display_text)
    if match:
        try:
            state["brightness"] = float(match.group(1))
        except ValueError:
            pass

    window_text = sections.get("window", "")
    focus = _index_of(r"mCurrentFocus=Window\{\S+ \S+ (\S+)/(\S+)\}", window_text)
    if focus:
        package, activity = focus.group(1), focus.group(2)
        state["foreground"] = {
            "package": package,
            "activity": activity,
            "label": _PACKAGE_LABELS.get(package, package),
        }
        low = f"{package} {activity}".lower()
        state["dreaming"] = "dream" in low or "screensaver" in low

    state["media"] = _media_state(
        _parse_sessions(sections.get("media", "")),
        _parse_sessions(sections.get("media2", "")) if "media2" in sections else None,
        sample_seconds,
    )

    media = state["media"]
    if not probe_ok or state["power"] is None:
        state["verdict"] = "unknown"
        state["notes"].append("the probe did not return a power state")
    elif state["power"] in ("asleep", "dozing") or state["screen"] == "off":
        state["verdict"] = "asleep"
    elif state["dreaming"]:
        state["verdict"] = "on_screensaver"
    elif media and media["playing"] and media["stalled"]:
        state["verdict"] = "on_and_stalled"
    elif (media and media["playing"]) or (
            state["last_input_seconds"] is not None
            and state["last_input_seconds"] <= IDLE_AFTER_SECONDS):
        state["verdict"] = "on_and_in_use"
    elif state["last_input_seconds"] is None and media is None:
        state["verdict"] = "on_unknown_activity"
        state["notes"].append("no recent input time and no media session to judge use")
    else:
        state["verdict"] = "on_idle"

    state["notes"].append(
        "adb reports the box, not the panel's backlight or the selected HDMI input")
    return state


def tv_state(address: str | None = None, *, sample_seconds: float = 2.0) -> dict:
    """Probe the TV for power, wakefulness, foreground app and real playback."""
    checked_at = time.time()
    target = address or ensure_connected(quiet=True)
    if target is None:
        return parse_state("", address=tv_address(), reachable=False,
                           sample_seconds=sample_seconds, checked_at=checked_at)
    probe = adb(["shell", _probe_script(sample_seconds)], address=target,
                timeout=20, quiet=True)
    return parse_state(probe or "", address=target, reachable=True,
                       probe_ok=probe is not None,
                       sample_seconds=sample_seconds, checked_at=checked_at)


_VERDICTS = {
    "on_and_in_use": "on and in use",
    "on_and_stalled": "on, but playback is stuck",
    "on_idle": "on but idle",
    "on_screensaver": "on, showing the screensaver",
    "on_unknown_activity": "on, but I can't tell whether it is in use",
    "asleep": "asleep (screen off)",
    "off_or_unreachable": "off or unreachable",
    "unknown": "state unknown",
}


def state_text(state: dict) -> str:
    """One short block for the `media` tool (never a guess)."""
    verdict = _VERDICTS.get(state.get("verdict", ""), "state unknown")
    age = state.get("last_input_seconds")
    when = f" (last remote input {_duration(age)} ago)" if age is not None else ""
    lines = [f"TV: {verdict}{when}"]

    power = state.get("power") or "unknown"
    bits = [f"power {power}"]
    if state.get("screen"):
        bits.append(f"screen {state['screen']}")
    if state.get("brightness") is not None:
        bits.append(f"brightness {round(state['brightness'] * 100)}%")
    lines.append("  " + ", ".join(bits))

    foreground = state.get("foreground")
    if foreground:
        lines.append(f"  foreground: {foreground['label']} ({foreground['package']})")

    media = state.get("media")
    if media:
        # PlaybackState positions and deltas are milliseconds.
        clock = media.get("position")
        at = ""
        if isinstance(clock, int) and clock >= 0:
            seconds = clock // 1000
            at = (f" at {seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
                  if seconds >= 3600 else f" at {seconds // 60}:{seconds % 60:02d}")
        if media.get("stalled"):
            tail = f", but the position did not move over {state.get('sample_seconds', 0):g}s"
        elif media.get("advancing"):
            tail = ", and it is progressing"
        else:
            tail = ""
        lines.append(f"  media: {media['label']} playing{at}{tail}"
                     if media.get("playing") else
                     f"  media: {media['label']} paused{at}")

    for note in state.get("notes", [])[:2]:
        lines.append(f"  · {note}")
    return "\n".join(lines)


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


def cmd_tv(args) -> int:
    """Entry point for ``freeda tv ...``."""
    rest = [str(token) for token in (getattr(args, "rest", None) or [])]
    action = rest[0].strip().lower() if rest else "status"

    if action in ("status", "info", "check"):
        return print_status()

    if action == "state":
        state = tv_state()
        if "--json" in rest:
            print(json.dumps(state, indent=2))
        else:
            print(state_text(state))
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
