"""``freeda tv state`` / ``media(action="tv_state")``.

The parser is fed canned ``dumpsys`` transcripts, so no adb, TV or network is
touched (the rule that tests never open a live backend). The tool test fakes
``freeda_cli_tv`` the same way ``test_media_control_tv.py`` does.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from freeda_app.integrations import media_control_tool as mct

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "freeda-cli"))
import freeda_cli_tv as tv  # noqa: E402


# ---------------------------------------------------------------------------
# Canned probe transcripts
# ---------------------------------------------------------------------------
def session(package: str, *, active: bool, state: int, position: int, speed: float = 1.0) -> str:
    return (
        f"      package={package}\n"
        f"      active={'true' if active else 'false'}\n"
        "      state=PlaybackState {state=%d, position=%d, buffered position=0, "
        "speed=%s, updated=742053259, actions=379, error=null}" % (state, position, speed)
    )


def probe(*, wakefulness="Awake", display_state="ON", screen="ON", brightness="0.39763778",
          last_input=384283082, ago=611741, wake=374663633,
          focus="com.google.android.youtube.tv/com.google.android.apps.youtube.tv.activity.MainActivity",
          media="", media2=None, uptime="384500.0 900000.0",
          load="23.06 23.17 23.64 3/900 1"):
    lines = [
        "__FREEDA_HEAD__", uptime, load,
        "__FREEDA_POWER__",
        f"  mWakefulness={wakefulness}",
        f"  mLastWakeTime={wake} (10231190 ms ago)",
        f"  mLastUserActivityTime={last_input} ({ago} ms ago)",
        f"Display Power: state={display_state}",
        "__FREEDA_DISPLAY__",
        f"    mScreenState={screen}",
        f"    mBrightnessState={brightness}",
        "__FREEDA_WINDOW__",
        f"  mCurrentFocus=Window{{bec1c5b u0 {focus}}}",
        f"  mFocusedApp=ActivityRecord{{183199c u0 {focus} t12419}}",
        "__FREEDA_MEDIA__", media,
    ]
    if media2 is not None:
        lines += ["__FREEDA_MEDIA2__", media2]
    lines += [
        "__FREEDA_ACTIVITY__",
        f"    mResumedActivity: ActivityRecord{{183199c u0 {focus} t12419}}",
    ]
    return "\n".join(lines)


YOUTUBE = "com.google.android.youtube.tv"
BLUETOOTH = "com.android.bluetooth"


def play(position: int) -> str:
    return session(YOUTUBE, active=True, state=3, position=position)


# ---------------------------------------------------------------------------
# parse_state
# ---------------------------------------------------------------------------
def test_advancing_playback_is_on_and_in_use():
    state = tv.parse_state(probe(media=play(67343), media2=play(69343)), sample_seconds=2.0)
    assert state["verdict"] == "on_and_in_use"
    assert state["media"]["progress_checked"] is True
    assert state["media"]["advancing"] is True
    assert state["media"]["stalled"] is False
    assert state["foreground"]["label"] == "YouTube"
    assert state["last_input_seconds"] == 611.741


def test_frozen_playback_is_reported_as_stalled():
    state = tv.parse_state(probe(media=play(67343), media2=play(67343)), sample_seconds=2.0)
    assert state["verdict"] == "on_and_stalled"
    assert state["media"]["stalled"] is True
    assert state["media"]["advancing"] is False


def test_a_paused_session_is_not_counted_as_watching():
    paused = session(YOUTUBE, active=True, state=2, position=67343, speed=0.0)
    state = tv.parse_state(probe(media=paused, media2=paused, ago=900000), sample_seconds=2.0)
    assert state["verdict"] == "on_idle"
    assert state["media"]["playing"] is False


def test_recent_remote_input_is_in_use_without_media():
    state = tv.parse_state(probe(ago=30000))
    assert state["verdict"] == "on_and_in_use"
    assert state["media"] is None


def test_old_input_and_no_media_is_idle():
    state = tv.parse_state(probe(ago=1200000))
    assert state["verdict"] == "on_idle"


def test_asleep_when_the_box_is_dozing():
    state = tv.parse_state(probe(wakefulness="Dozing", display_state="OFF", screen="OFF"))
    assert state["verdict"] == "asleep"


def test_screen_off_alone_is_asleep():
    state = tv.parse_state(probe(screen="OFF"))
    assert state["verdict"] == "asleep"


def test_the_screensaver_counts_as_not_in_use():
    state = tv.parse_state(probe(
        focus="com.android.systemui/com.android.systemui.dreams.DreamActivity", ago=1200000))
    assert state["verdict"] == "on_screensaver"


def test_unreachable_is_not_reported_as_off_for_certain():
    state = tv.parse_state("", reachable=False, address="Android.local:5555")
    assert state["verdict"] == "off_or_unreachable"
    assert any("not observable" in note for note in state["notes"])


def test_a_failed_probe_is_unknown_not_off():
    state = tv.parse_state("", reachable=True, probe_ok=False)
    assert state["verdict"] == "unknown"
    assert any("did not return a power state" in note for note in state["notes"])


def test_the_active_session_wins_over_a_background_one():
    bluetooth = session(BLUETOOTH, active=False, state=7, position=0, speed=0.0)
    state = tv.parse_state(probe(media=bluetooth + "\n" + play(10), media2=None))
    assert state["media"]["package"] == YOUTUBE


def test_text_names_the_state_foreground_and_media():
    state = tv.parse_state(probe(media=play(67343), media2=play(67343)), sample_seconds=2.0)
    text = tv.state_text(state)
    assert "TV: on, but playback is stuck" in text
    assert "last remote input 10m ago" in text
    assert "foreground: YouTube" in text
    assert "media: YouTube playing at 1:07" in text


def test_text_for_an_unreachable_tv_does_not_claim_it_is_off():
    text = tv.state_text(tv.parse_state("", reachable=False))
    assert "off or unreachable" in text
    assert "not observable" in text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def test_cli_state_json(monkeypatch, capsys):
    fake = {"reachable": True, "verdict": "on_and_in_use", "notes": []}
    monkeypatch.setattr(tv, "tv_state", lambda: fake)
    code = tv.cmd_tv(SimpleNamespace(rest=["state", "--json"]))
    assert code == 0
    assert json.loads(capsys.readouterr().out) == fake


def test_cli_state_text(monkeypatch, capsys):
    fake = {"reachable": True, "verdict": "on_and_in_use", "notes": []}
    monkeypatch.setattr(tv, "tv_state", lambda: fake)
    monkeypatch.setattr(tv, "state_text", lambda state: "TV: on and in use")
    assert tv.cmd_tv(SimpleNamespace(rest=["state"])) == 0
    assert capsys.readouterr().out.strip() == "TV: on and in use"


def test_cli_state_is_unreachable_with_a_nonzero_exit(monkeypatch, capsys):
    fake = {"reachable": False, "verdict": "off_or_unreachable", "notes": []}
    monkeypatch.setattr(tv, "tv_state", lambda: fake)
    monkeypatch.setattr(tv, "state_text", lambda state: "TV: off or unreachable")
    assert tv.cmd_tv(SimpleNamespace(rest=["state"])) == 1


# ---------------------------------------------------------------------------
# The media tool
# ---------------------------------------------------------------------------
class FakeTV:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def tv_state(self):
        if self.fail:
            raise RuntimeError("adb vanished")
        self.calls += 1
        return {"verdict": "on_and_in_use"}

    def state_text(self, state):
        return f"TV: {state['verdict']} (fake)"


def test_media_tool_tv_state_returns_the_cli_report(monkeypatch):
    fake = FakeTV()
    monkeypatch.setattr(mct, "_tv_module", lambda: fake)
    assert mct.MediaControlTool._run(None, "tv_state", {"action": "tv_state"}) == \
        "TV: on_and_in_use (fake)"
    assert fake.calls == 1


def test_media_tool_tv_state_does_not_claim_success_on_failure(monkeypatch):
    monkeypatch.setattr(mct, "_tv_module", lambda: FakeTV(fail=True))
    said = mct.MediaControlTool._run(None, "tv_state", {"action": "tv_state"})
    assert said.startswith("Could not check the Freeda TV")


def test_tv_state_is_a_declared_action():
    assert "tv_state" in mct.MediaControlTool.parameters["properties"]["action"]["enum"]
    assert "tv_state" in mct.MediaControlTool.description


def test_the_real_cli_exposes_the_state_controls():
    assert callable(getattr(tv, "tv_state", None))
    assert callable(getattr(tv, "state_text", None))
    assert callable(getattr(tv, "parse_state", None))


def test_probe_script_skips_the_second_sample_when_asked():
    assert "sleep" not in tv._probe_script(0)
    assert "sleep 2" in tv._probe_script(2.0)
    assert "__FREEDA_MEDIA2__" in tv._probe_script(1.5)