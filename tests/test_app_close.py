"""The standalone IDE and GitHub windows' close buttons.

A pywebview ``js_api`` call runs on a worker thread and returns through the main
run loop. Destroying the window inside the handler stops that loop first, so the
worker never returns and the process hangs with the window already gone — the
large orb's old bug (decision 0089). Both ``close`` methods must schedule the
teardown, not destroy synchronously.
"""
from __future__ import annotations

import threading

import pytest

from freeda_app.surfaces import github
from freeda_app.surfaces import ide


class _FakeTimer:
    """Records the schedule instead of running it on a real thread."""

    made: list["_FakeTimer"] = []

    def __init__(self, delay, fn, *args, **kwargs):
        self.delay, self.fn, self.args = delay, fn, args
        self.started = False
        _FakeTimer.made.append(self)

    def start(self) -> None:
        self.started = True


@pytest.fixture()
def timers(monkeypatch):
    _FakeTimer.made = []
    monkeypatch.setattr(threading, "Timer", _FakeTimer)
    return _FakeTimer.made


class _Win:
    def __init__(self) -> None:
        self.destroyed = False

    def destroy(self) -> None:
        self.destroyed = True


def test_github_close_is_deferred_not_synchronous(timers):
    api = github.Api(root=".")
    win = _Win()
    api.win = win

    api.close()

    assert win.destroyed is False                      # the js_api call can still return
    assert len(timers) == 1 and timers[0].started
    assert 0 < timers[0].delay <= 1.0
    timers[0].fn()                                     # then the timer destroys it
    assert win.destroyed is True


def test_ide_close_is_deferred_not_synchronous(timers):
    api = ide.Api(root=".")
    win = _Win()
    api.win = win

    api.close()

    assert win.destroyed is False
    assert len(timers) == 1 and timers[0].started
    assert 0 < timers[0].delay <= 1.0
    timers[0].fn()                                     # the scheduled teardown
    assert win.destroyed is True