"""Radio control in the ``media`` tool (decision 0114).

The owner asked to open and close the Freeda Radio window, play a named station,
and be told when a station is not saved. Ships behind ``FREEDA_RADIO`` (default
off): with the flag off every path behaves exactly as before.
"""
from __future__ import annotations

from freeda_app.shared import apps
from freeda_app.integrations import media_control_tool as mct
from freeda_app.surfaces import radio_player
from freeda_app.shared import surface

SAVED = {"kiss", "nrg", "nation", "classic", "capital", "homeboyz"}


class _Here:
    """A stand-in Surface: the face decides phone vs desktop."""

    def __init__(self, face: str = "desktop") -> None:
        self.face = face
        self.label = surface.label_for(face)
        self.sent: list = []

    def emit(self, name: str, data: dict) -> bool:
        self.sent.append((name, data))
        return True


def _run(face: str, action: str, **args) -> tuple[str, _Here]:
    here = _Here(face)
    said = mct.MediaControlTool._run(here, action, {"action": action, **args})
    return said, here


# ---------------------------------------------------------------------------
# Flag gating: the flag-off path is unchanged
# ---------------------------------------------------------------------------
def test_flag_off_does_not_offer_radio_actions(monkeypatch):
    monkeypatch.delenv("FREEDA_RADIO", raising=False)
    assert mct.radio_enabled() is False
    enum = mct.MediaControlTool().parameters["properties"]["action"]["enum"]
    assert "open_radio" not in enum and "close_radio" not in enum


def test_flag_on_offers_radio_actions(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    enum = mct.MediaControlTool().parameters["properties"]["action"]["enum"]
    assert "open_radio" in enum and "close_radio" in enum


def test_flag_off_keeps_the_desktop_refusal(monkeypatch):
    monkeypatch.delenv("FREEDA_RADIO", raising=False)
    said, _ = _run("desktop", "play", kind="radio", query="kiss")
    assert "isn't available here" in said


def test_flag_off_reports_radio_actions_as_off(monkeypatch):
    monkeypatch.delenv("FREEDA_RADIO", raising=False)
    said, _ = _run("desktop", "open_radio")
    assert "off" in said and "FREEDA_RADIO" in said


# ---------------------------------------------------------------------------
# Open / close
# ---------------------------------------------------------------------------
def test_open_radio_opens_the_window_and_tunes_the_station(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    opened, commands = {}, []
    monkeypatch.setattr(apps, "open_app", lambda name: opened.update({"name": name}) or {"app": name, "open": True})
    monkeypatch.setattr(apps, "send_command", lambda name, cmd: commands.append((name, cmd)))

    said, _ = _run("desktop", "open_radio", query="nrg")

    assert opened["name"] == "radio"
    assert commands == [("radio", {"action": "tune", "station": "nrg"})]
    assert "NRG" in said


def test_open_radio_without_a_station_does_not_tune(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    commands = []
    monkeypatch.setattr(apps, "open_app", lambda name: {"app": name, "open": True})
    monkeypatch.setattr(apps, "send_command", lambda name, cmd: commands.append((name, cmd)))

    said, _ = _run("desktop", "open_radio")

    assert commands == []
    assert "opened" in said


def test_open_radio_on_the_phone_points_at_the_desktop(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    monkeypatch.setattr(apps, "open_app", lambda name: (_ for _ in ()).throw(AssertionError("phone must not open a desktop window")))
    said, _ = _run("phone", "open_radio")
    assert "Desktop" in said


def test_close_radio_quits_the_window(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    monkeypatch.setattr(apps, "close_app", lambda name: {"app": name, "closed": True})
    said, _ = _run("desktop", "close_radio")
    assert "Closed" in said


def test_close_radio_says_when_it_was_not_running(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    monkeypatch.setattr(apps, "close_app", lambda name: {"app": name, "closed": False})
    said, _ = _run("desktop", "close_radio")
    assert "wasn't running" in said


# ---------------------------------------------------------------------------
# Playing a station / the "not saved" reply
# ---------------------------------------------------------------------------
def test_desktop_play_radio_opens_the_player_tuned(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    opened, commands = {}, []
    monkeypatch.setattr(apps, "open_app", lambda name: opened.update({"name": name}) or {"app": name, "open": True})
    monkeypatch.setattr(apps, "send_command", lambda name, cmd: commands.append((name, cmd)))

    said, _ = _run("desktop", "play", kind="radio", query="kiss")

    assert opened["name"] == "radio"
    assert commands == [("radio", {"action": "tune", "station": "kiss"})]
    assert "Kiss" in said


def test_unknown_station_is_reported_and_never_played(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")

    def boom(name):
        raise AssertionError("must not open a player for an unsaved station")

    monkeypatch.setattr(apps, "open_app", boom)
    said, _ = _run("desktop", "play", kind="radio", query="radio-nairobi")

    assert "not a saved station" in said or "no saved station" in said
    for key in ("kiss", "nrg", "nation"):
        assert key in said


def test_phone_unknown_station_is_reported_not_raised(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")

    def boom(*a, **k):
        raise AssertionError("must not resolve an unsaved station")

    monkeypatch.setattr(mct.mobile_media, "play", boom)
    said, here = _run("phone", "play", kind="radio", query="radio-nairobi")

    assert "no saved station" in said
    assert here.sent == []  # nothing was queued for the phone


def test_phone_saved_station_still_plays(monkeypatch):
    monkeypatch.setenv("FREEDA_RADIO", "1")
    said, here = _run("phone", "play", kind="radio", query="kiss")

    assert "Kiss" in said and "on the phone" in said
    assert here.sent and here.sent[0][0] == "media"


# ---------------------------------------------------------------------------
# The player side of the mailbox
# ---------------------------------------------------------------------------
class _Win:
    def __init__(self) -> None:
        self.calls: list = []

    def evaluate_js(self, js: str) -> None:
        self.calls.append(js)

    def destroy(self) -> None:
        self.calls.append("destroy")


def test_player_tunes_on_a_tune_command():
    win = _Win()
    radio_player._run_command({"action": "tune", "station": "classic"}, win)
    assert win.calls == ['window.remoteControl(\'tune\', "classic")']


def test_player_closes_on_a_close_command():
    win = _Win()
    radio_player._run_command({"action": "close"}, win)
    assert win.calls == ["destroy"]


def test_player_page_handles_tune_and_reports_ready():
    assert "cmd === 'tune'" in radio_player.RADIO_JS
    assert "api().ready()" in radio_player.RADIO_JS
    assert hasattr(radio_player, "command_loop")