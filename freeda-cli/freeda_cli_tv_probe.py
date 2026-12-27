"""What the TV is playing right now: the probe, its parsing and the text render.

Extracted from ``freeda_cli_tv``: the on-device probe script, session parsing,
media-state merge and ``state_text``. The module imports the adb/discovery
helpers back from ``freeda_cli_tv``; that circular pair is safe because
``freeda_cli_tv`` only imports this module at its end.
"""
from __future__ import annotations

import json
import re
import time

from freeda_cli_tv import (
    IDLE_AFTER_SECONDS,
    _PACKAGE_LABELS,
    adb,
    ensure_connected,
    tv_address,
)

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

