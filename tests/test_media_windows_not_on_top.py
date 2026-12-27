"""Media player windows are normal windows, not always-on-top (decision 0133).

Radio, music, video and movie windows must be sendable behind other apps and
brought forward again, exactly like the terminal window. Only the in-dashboard
dock chip (``media_player`` hub mode) stays above everything; that is not a
player and is not covered here.

Each test drives the real window-creation code with a fake ``webview`` layer, so
it fails if ``on_top=True`` ever returns to a player window.
"""
from __future__ import annotations

from freeda_app.surfaces import media_player
from freeda_app.surfaces import radio_player


# ---------------------------------------------------------------------------
# A minimal pywebview stand-in: one recorder, one fake window
# ---------------------------------------------------------------------------
class _Handle:
    """A pywebview event handle: ``handle += fn`` is a no-op here."""

    def __iadd__(self, _fn):
        return self


class _Events:
    """Matches pywebview's ``window.events.<name> += fn`` event handles."""

    _NAMES = ("closed", "closing", "loaded", "shown", "minimized",
              "maximized", "restored", "resized", "moved")

    def __init__(self) -> None:
        for name in self._NAMES:
            setattr(self, name, _Handle())


class _FakeWindow:
    def __init__(self) -> None:
        self.events = _Events()
        self.x = 0
        self.y = 0
        self.width = 400
        self.height = 300

    def restore(self) -> None:  # pragma: no cover - trivial
        pass

    def show(self) -> None:  # pragma: no cover - trivial
        pass


def _capture_create_window(monkeypatch, module) -> list:
    """Record every ``create_window`` call's kwargs for ``module``."""
    seen: list = []

    def fake_create_window(*args, **kwargs):
        seen.append(kwargs)
        return _FakeWindow()

    monkeypatch.setattr(module.webview, "create_window", fake_create_window)
    return seen


class _StubRestart:
    def saved_geometry(self, _name):  # noqa: D401 - stub
        return None

    def track(self, _fn):  # pragma: no cover - stub
        pass

    def install(self, *_a, **_k):  # pragma: no cover - stub
        pass


# ---------------------------------------------------------------------------
# Music / video / movie — the hub window the standalone shells open
# ---------------------------------------------------------------------------
def test_music_and_video_windows_are_not_always_on_top(monkeypatch):
    seen = _capture_create_window(monkeypatch, media_player)
    monkeypatch.setattr(media_player, "inplace_restart", _StubRestart())

    hub = media_player.MediaHub()
    hub.standalone = True            # one window only: no dock, no _raise
    hub.screen = lambda: {"ux": 0, "uy": 0, "uw": 1512, "uh": 870}

    hub._open("music")
    hub._open("video")

    assert len(seen) == 2
    assert all(kw["on_top"] is False for kw in seen), [k.get("on_top") for k in seen]


def test_movie_mode_also_opens_not_always_on_top(monkeypatch):
    """``video_player.py --movies`` reuses the video window; keep it normal too."""
    seen = _capture_create_window(monkeypatch, media_player)
    monkeypatch.setattr(media_player, "inplace_restart", _StubRestart())

    hub = media_player.MediaHub()
    hub.standalone = True
    hub.movie_mode = True
    hub.screen = lambda: {"ux": 0, "uy": 0, "uw": 1512, "uh": 870}

    hub._open("video")

    assert seen and seen[0]["on_top"] is False


# ---------------------------------------------------------------------------
# Radio — its own standalone window in radio_player.main
# ---------------------------------------------------------------------------
def test_radio_window_is_not_always_on_top(monkeypatch):
    seen = _capture_create_window(monkeypatch, radio_player)

    class _Identity:
        on_gui_ready = staticmethod(lambda: None)

        def adopt(self, _args):  # pragma: no cover - stub
            pass

        def prepare(self):  # pragma: no cover - stub
            pass

    monkeypatch.setattr(radio_player, "_IDENTITY", _Identity())
    monkeypatch.setattr(radio_player, "_load_table", lambda: {})
    monkeypatch.setattr(radio_player, "_station_payload",
                        lambda _table: [{"key": "kiss"}])
    monkeypatch.setattr(radio_player, "inplace_restart", _StubRestart())
    monkeypatch.setattr(radio_player.RadioApi, "_mini_geometry",
                        lambda self: (0, 0, 560, 108))
    monkeypatch.setattr(radio_player.webview, "start", lambda *_a, **_k: None)

    radio_player.main([])

    assert seen and seen[0]["on_top"] is False
