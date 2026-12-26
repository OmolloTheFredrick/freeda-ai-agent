"""Closing a media player must not hang the process (decision 0134).

pywebview runs a JS-API method on a **non-daemon** worker thread, then delivers
the return value with ``evaluate_js``. Destroying the window *inside* the method
stops the Cocoa run loop first, so that worker blocks forever in ``evaluate_js``
and the process can never exit — the "close button crashes / needs Force stop"
report. The player close paths defer the destroy through
``media_core.destroy_soon`` so the bridge returns before the window goes away.
"""
from __future__ import annotations

from freeda_app.integrations import media_core
from freeda_app.surfaces import media_player
from freeda_app.surfaces import radio_player


class _FakeWindow:
    def __init__(self) -> None:
        self.destroyed = 0

    def destroy(self) -> None:
        self.destroyed += 1


class _Timer:
    def __init__(self, delay, fn) -> None:
        self.delay = delay
        self.fn = fn
        self.started = False

    def start(self) -> None:
        self.started = True


def _patch_timer(monkeypatch):
    timers = []

    def timer(delay, fn):
        t = _Timer(delay, fn)
        timers.append(t)
        return t

    monkeypatch.setattr(media_core.threading, "Timer", timer)
    return timers


# ---------------------------------------------------------------------------
# The shared helper
# ---------------------------------------------------------------------------
def test_destroy_soon_defers_the_destroy(monkeypatch):
    timers = _patch_timer(monkeypatch)
    win = _FakeWindow()

    media_core.destroy_soon(win)

    assert win.destroyed == 0                 # not destroyed synchronously
    assert timers and timers[0].started and timers[0].delay > 0
    timers[0].fn()                            # the deferred callback runs
    assert win.destroyed == 1


def test_destroy_soon_swallows_a_window_that_is_already_gone(monkeypatch):
    timers = _patch_timer(monkeypatch)

    class _Gone:
        def destroy(self):
            raise RuntimeError("already closed")

    media_core.destroy_soon(_Gone())
    timers[0].fn()                            # must not raise


# ---------------------------------------------------------------------------
# The player close paths use the helper (music / video / movie, and radio)
# ---------------------------------------------------------------------------
def test_music_close_defers_to_destroy_soon(monkeypatch):
    seen = []
    monkeypatch.setattr(media_player, "destroy_soon", lambda win: seen.append(win))
    hub = media_player.MediaHub()
    win = _FakeWindow()
    hub.music = win

    hub.close_window("music")

    assert seen == [win] and win.destroyed == 0


def test_video_close_defers_to_destroy_soon(monkeypatch):
    seen = []
    monkeypatch.setattr(media_player, "destroy_soon", lambda win: seen.append(win))
    hub = media_player.MediaHub()
    win = _FakeWindow()
    hub.video = win

    hub.close_window("video")

    assert seen == [win] and win.destroyed == 0


def test_radio_close_defers_to_destroy_soon(monkeypatch):
    seen = []
    monkeypatch.setattr(radio_player, "destroy_soon", lambda win: seen.append(win))
    api = radio_player.RadioApi()
    win = _FakeWindow()
    api.win = win

    api.close()

    assert seen == [win] and win.destroyed == 0