"""The large orb's close must close it, not hang (decision 0089).

A pywebview ``js_api`` call returns its result on a worker thread and blocks on
a semaphore until the main thread runs the JS completion; destroying the window
first leaves that completion unrun, so the (non-daemon) worker blocks forever and
the process hangs with the window gone. ``_close_all_soon`` schedules the
teardown instead, so the api call returns first. These guards keep every
``js_api`` close path on that deferred route.
"""
from __future__ import annotations

import types

import pytest

from freeda_app.surfaces import freeda


@pytest.fixture
def timers(monkeypatch):
    """Capture ``threading.Timer`` schedules without starting anything."""
    calls = []

    class FakeTimer:
        def __init__(self, delay, func, *args, **kwargs):
            calls.append((delay, func))

        def start(self):
            return None

    # ``freeda`` references ``threading.Timer`` through its module global, so
    # swap the whole name to avoid touching the real threading module.
    monkeypatch.setattr(freeda, "threading", types.SimpleNamespace(Timer=FakeTimer))
    return calls


def test_close_all_soon_schedules_instead_of_running(timers, monkeypatch):
    ran = []
    monkeypatch.setattr(freeda, "_close_all", lambda: ran.append(1))

    freeda._close_all_soon()

    assert ran == []                       # never destroys on the caller's thread
    assert len(timers) == 1
    delay, func = timers[0]
    assert func is freeda._close_all       # the teardown, deferred
    assert 0 < delay <= 1.0                # short, but after the api call returns


@pytest.mark.parametrize("api", [freeda.BarApi, freeda.SysApi, freeda.JiraApi,
                                 freeda.NewsApi])
def test_js_api_close_paths_defer(api, monkeypatch):
    def boom():                            # _close_all must not run synchronously
        raise AssertionError("close_all destroyed a window from the js_api thread")

    seen: list[int] = []
    monkeypatch.setattr(freeda, "_close_all", boom)
    monkeypatch.setattr(freeda, "_close_all_soon", lambda: seen.append(1))

    api().close_all()

    assert seen == [1]


def test_orb_close_uses_the_configured_callback(monkeypatch):
    from freeda_app.runtime import assistant

    seen: list[int] = []
    monkeypatch.setattr(assistant.Z, "ca", lambda: seen.append(1))

    assistant.OrbApi().close_all()

    assert seen == [1]


def test_freeda_hands_the_orb_a_deferred_callback():
    # The orb's ``close_all`` goes through ``assistant.Z.ca``, which freeda sets
    # from ``close_all=`` in ``assistant.configure``. Guard that the value is the
    # deferred helper and not ``_close_all`` itself.
    import inspect

    # The implementation moved into extracted leaf modules; read them all.
    src = inspect.getsource(freeda)
    for leaf in ("freeda_mains", "freeda_widget_loops", "freeda_widget_data",
                 "freeda_layout", "freeda_mini_apps"):
        mod = __import__(f"freeda_app.surfaces.{leaf}", fromlist=["x"])
        src += inspect.getsource(mod)
    assert "close_all=_close_all_soon" in src or "close_all=_facade()._close_all_soon" in src
    assert "close_all=_close_all," not in src
