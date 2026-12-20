"""``media`` with ``device=tv``: play/stop go to the Freeda TV, not this device.

The tool reaches the TV through the CLI's deep-link controls
(``freeda-cli/freeda_cli_tv.py``). No real TV, adb or yt-dlp is touched here:
the TV module is faked, matching the rule that tests never open a live backend.
"""
from __future__ import annotations

import sys

from freeda_app.integrations import media_control_tool as mct


class FakeTV:
    """A stand-in for ``freeda_cli_tv`` that records what was asked of it."""

    def __init__(self, code: int = 0):
        self.code = code
        self.calls: list[tuple] = []

    def play_target(self, kind: str, target: str) -> int:
        self.calls.append(("play_target", kind, target))
        return self.code

    def play_radio(self, station) -> int:
        self.calls.append(("play_radio", station))
        return self.code

    def stop(self, kind=None) -> int:
        self.calls.append(("stop", kind))
        return self.code


def run_tv(monkeypatch, fake, *, action="play", kind="music", query="lofi beats", device="tv"):
    monkeypatch.setattr(mct, "_tv_module", lambda: fake)
    return mct.MediaControlTool._run(
        None, action, {"action": action, "kind": kind, "query": query, "device": device})


def test_tv_play_music_resolves_and_plays_on_the_tv(monkeypatch):
    fake = FakeTV()
    said = run_tv(monkeypatch, fake, action="play", kind="music", query="lofi beats")
    assert fake.calls == [("play_target", "music", "lofi beats")]
    assert "Freeda TV" in said


def test_tv_play_radio_uses_the_station(monkeypatch):
    fake = FakeTV()
    run_tv(monkeypatch, fake, action="play", kind="radio", query="kiss")
    assert fake.calls == [("play_radio", "kiss")]


def test_tv_play_movie_maps_to_the_video_player(monkeypatch):
    fake = FakeTV()
    run_tv(monkeypatch, fake, action="play", kind="movie", query="spiderman 3")
    assert fake.calls == [("play_target", "video", "spiderman 3")]


def test_tv_stop_closes_the_player(monkeypatch):
    fake = FakeTV()
    said = run_tv(monkeypatch, fake, action="stop", kind="music")
    assert fake.calls == [("stop", None)]
    assert "Stopped" in said


def test_tv_play_of_an_unknown_kind_is_refused(monkeypatch):
    fake = FakeTV()
    said = run_tv(monkeypatch, fake, action="play", kind="podcast", query="x")
    assert fake.calls == []
    assert "isn't supported" in said


def test_tv_unreachable_reports_rather_than_claiming_success(monkeypatch):
    fake = FakeTV(code=1)
    said = run_tv(monkeypatch, fake, action="play", kind="music", query="x")
    assert fake.calls  # it tried
    assert said.startswith("Could not reach the Freeda TV")


def test_default_device_never_touches_the_tv(monkeypatch):
    """With no device (or device=here) the TV module is not imported at all."""
    def boom():
        raise AssertionError("the TV must not be used for the default device")

    monkeypatch.setattr(mct, "_tv_module", boom)

    # A read-only action never needs the TV and must not reach for it.
    said = mct.MediaControlTool._run(None, "link", {"action": "link"})
    assert said == "Tell me what to look up."


def test_device_is_a_declared_parameter():
    props = mct.MediaControlTool.parameters["properties"]
    assert props["device"]["enum"] == ["here", "tv"]


def test_the_real_cli_tv_module_imports_and_exposes_the_controls(monkeypatch):
    """The lazy import finds ``freeda-cli/freeda_cli_tv.py`` without the CLI on path."""
    monkeypatch.delitem(sys.modules, "freeda_cli_tv", raising=False)
    tv = mct._tv_module()
    assert all(callable(getattr(tv, name, None)) for name in ("play_target", "play_radio", "stop"))
