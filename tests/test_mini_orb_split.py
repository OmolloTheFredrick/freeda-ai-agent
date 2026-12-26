"""Guards for the multi-window launcher (decisions 0075 and 0078).

The launcher can run as one window (default) or as three: a fixed-size orb
window that never resizes, an app-fan window, and a prompt-box window. The orb
must never be carried by a resize, opening the box must not touch the fan, and
the flag-off path must stay the single window it has always been.
"""
from __future__ import annotations

import sys
import types

import pytest

from freeda_app.surfaces import mini_orb


@pytest.fixture(autouse=True)
def _restore_split(monkeypatch):
    """Every test starts on the flag-off path, whatever ran before it."""
    monkeypatch.setattr(mini_orb, "SPLIT", False)


def _fake_appkit(monkeypatch) -> None:
    screen = types.SimpleNamespace(
        origin=types.SimpleNamespace(x=0, y=0),
        size=types.SimpleNamespace(width=1000, height=1000),
    )
    fake = types.ModuleType("AppKit")
    fake.NSMakeRect = lambda x, y, w, h: (x, y, w, h)
    fake.NSScreen = types.SimpleNamespace(
        screens=lambda: [types.SimpleNamespace(frame=lambda: screen)]
    )
    monkeypatch.setitem(sys.modules, "AppKit", fake)


class _FakeNS:
    def __init__(self) -> None:
        self.frames: list = []
        self.ordered_out = 0
        self.ordered_in = 0
        self.level = None

    def setFrame_display_animate_(self, rect, display, animate) -> None:
        self.frames.append((rect, display, animate))

    def setCollectionBehavior_(self, behaviour) -> None:
        pass

    def setLevel_(self, level) -> None:
        self.level = level

    def orderFrontRegardless(self) -> None:
        self.ordered_in += 1

    def orderOut_(self, _sender) -> None:
        self.ordered_out += 1


def test_the_four_roles_share_one_page():
    assert "__MINI_ROLE__" not in mini_orb.PAGE
    assert 'MINI_ROLE = "single"' in mini_orb.PAGE
    assert 'MINI_ROLE = "orb"' in mini_orb.ORB_PAGE
    assert 'MINI_ROLE = "surface"' in mini_orb.SURFACE_PAGE
    assert 'MINI_ROLE = "panel"' in mini_orb.PANEL_PAGE


def test_each_window_paints_only_its_own_layer():
    orb, fan, panel = mini_orb.ORB_PAGE, mini_orb.SURFACE_PAGE, mini_orb.PANEL_PAGE
    # The orb window hides the wide surfaces that used to be rescaled with it.
    assert "body.orb-only #panel" in orb
    assert "body.orb-only #radial-apps" in orb
    # The fan window hides the orb and the prompt box.
    assert "body.surface-only #orbbox" in fan
    assert "body.surface-only #panel" in fan
    # The prompt-box window hides the orb and the fan.
    assert "body.panel-only #orbbox" in panel
    assert "body.panel-only #radial-apps" in panel
    assert "body.panel-only #panel { margin: 0 0 12px 0; }" in panel


def test_panel_js_follows_the_window_that_owns_each_layer(monkeypatch):
    orb_win, fan_win, panel_win = object(), object(), object()
    calls: list = []
    monkeypatch.setattr(mini_orb, "_eval", lambda w, code: calls.append((w, code)))
    monkeypatch.setattr(mini_orb, "_js", lambda code: calls.append((orb_win, code)))
    monkeypatch.setattr(mini_orb, "window", orb_win)
    monkeypatch.setattr(mini_orb, "surface", fan_win)
    monkeypatch.setattr(mini_orb, "panelwin", panel_win)

    # Flag off: the single window still owns the panel and the fan.
    mini_orb._js_panel("setPanel(true)")
    assert calls == [(orb_win, "setPanel(true)")]

    calls.clear()
    mini_orb.use_split(True)
    mini_orb._js_panel("setPanel(true)")     # prompt box -> its window
    mini_orb._js_fan("setRadial(true)")      # fan -> its window
    assert (panel_win, "setPanel(true)") in calls
    assert (fan_win, "setRadial(true)") in calls
    assert all(w is not orb_win for w, _ in calls)


def test_flag_off_still_sends_setradial_to_the_single_window(monkeypatch):
    """The fan is painted by the single window when the launcher is not split,
    so `set_radial` must reach it there (the split path must not swallow it)."""
    single: list = []
    other: list = []
    monkeypatch.setattr(mini_orb, "SPLIT", False)
    monkeypatch.setattr(mini_orb, "surface", None)
    monkeypatch.setattr(mini_orb, "panelwin", None)
    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "_js", lambda code: single.append(code))
    monkeypatch.setattr(mini_orb, "_eval", lambda w, code: other.append((w, code)))
    monkeypatch.setattr(mini_orb, "refresh_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "_place", lambda: None)
    monkeypatch.setattr(mini_orb, "radial_open", False)

    mini_orb.set_radial(True)

    assert "setRadial(true)" in single
    assert other == []


def test_split_resizes_only_the_fan_and_box_never_the_orb(monkeypatch):
    """The whole point: the orb's window must never take a frame change, so it
    cannot be painted at the window's top-left for a frame (decision 0070)."""
    _fake_appkit(monkeypatch)
    orb_win, fan_win, panel_win = object(), object(), object()
    orb_ns, fan_ns, panel_ns = _FakeNS(), _FakeNS(), _FakeNS()
    monkeypatch.setattr(mini_orb, "window", orb_win)
    monkeypatch.setattr(mini_orb, "surface", fan_win)
    monkeypatch.setattr(mini_orb, "panelwin", panel_win)
    monkeypatch.setattr(mini_orb, "_geometry", lambda *a: (10, 20, 131, 131))
    monkeypatch.setattr(mini_orb, "_surface_geometry", lambda *a: (10, 20, 380, 380))
    monkeypatch.setattr(mini_orb, "_panel_geometry", lambda *a: (100, 200, 487, 194))
    monkeypatch.setattr(
        mini_orb, "_ns_window",
        lambda w: {id(orb_win): orb_ns, id(fan_win): fan_ns, id(panel_win): panel_ns}[id(w)],
    )
    monkeypatch.setattr(mini_orb, "_on_main", lambda fn: fn())
    monkeypatch.setattr(mini_orb, "_last_place", None)
    monkeypatch.setattr(mini_orb, "_surface_shown", False)
    monkeypatch.setattr(mini_orb, "_last_panel_place", None)
    monkeypatch.setattr(mini_orb, "_panel_shown", False)
    monkeypatch.setattr(mini_orb, "panel_open", True)
    monkeypatch.setattr(mini_orb, "radial_open", True)

    mini_orb.use_split(True)
    mini_orb._place()

    assert orb_ns.frames == []                                   # the orb never resizes
    assert fan_ns.frames == [((10, 600, 380, 380), False, False)]  # its own window
    assert panel_ns.frames == [((100, 606, 487, 194), False, False)]
    assert orb_ns.ordered_in >= 1                                # the orb stays in front
    assert orb_ns.level == mini_orb.LEVEL_ORB


def test_each_extra_window_is_hidden_while_its_layer_is_down(monkeypatch):
    _fake_appkit(monkeypatch)
    fan_win, panel_win = object(), object()
    fan_ns, panel_ns = _FakeNS(), _FakeNS()
    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "surface", fan_win)
    monkeypatch.setattr(mini_orb, "panelwin", panel_win)
    monkeypatch.setattr(mini_orb, "_surface_geometry", lambda *a: (10, 20, 380, 380))
    monkeypatch.setattr(mini_orb, "_panel_geometry", lambda *a: (100, 200, 487, 194))
    monkeypatch.setattr(
        mini_orb, "_ns_window",
        lambda w: {id(fan_win): fan_ns, id(panel_win): panel_ns}.get(id(w)),
    )
    monkeypatch.setattr(mini_orb, "_on_main", lambda fn: fn())
    monkeypatch.setattr(mini_orb, "_last_place", None)
    monkeypatch.setattr(mini_orb, "_surface_shown", True)
    monkeypatch.setattr(mini_orb, "_last_panel_place", None)
    monkeypatch.setattr(mini_orb, "_panel_shown", True)
    monkeypatch.setattr(mini_orb, "panel_open", False)
    monkeypatch.setattr(mini_orb, "radial_open", False)

    mini_orb.use_split(True)
    mini_orb._place()

    assert fan_ns.ordered_out >= 1
    assert panel_ns.ordered_out >= 1
    assert fan_ns.frames == [] and panel_ns.frames == []
    assert mini_orb._surface_shown is False
    assert mini_orb._panel_shown is False
    assert mini_orb._last_place is None
    assert mini_orb._last_panel_place is None


def test_the_flag_off_path_still_resizes_the_single_window(monkeypatch):
    _fake_appkit(monkeypatch)
    win_ns = _FakeNS()
    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "surface", None)
    monkeypatch.setattr(mini_orb, "panelwin", None)
    monkeypatch.setattr(mini_orb, "_geometry", lambda *a: (10, 20, 380, 380))
    monkeypatch.setattr(mini_orb, "_ns_window", lambda w: win_ns)
    monkeypatch.setattr(mini_orb, "_on_main", lambda fn: fn())
    monkeypatch.setattr(mini_orb, "_last_place", None)
    monkeypatch.setattr(mini_orb, "panel_open", True)
    monkeypatch.setattr(mini_orb, "radial_open", True)

    mini_orb._place()

    assert win_ns.frames == [((10, 600, 380, 380), False, False)]


class _FakeTimer:
    instances: list = []

    def __init__(self, interval, fn, args=()):
        self.interval, self.fn, self.args = interval, fn, args
        self.cancelled = False
        self.daemon = False
        _FakeTimer.instances.append(self)

    def cancel(self) -> None:
        self.cancelled = True

    def start(self) -> None:
        pass


def _split_state(monkeypatch, **overrides):
    monkeypatch.setattr(mini_orb, "SPLIT", True)
    monkeypatch.setattr(mini_orb, "_geometry", lambda *a: (0, 0, 131, 131))
    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "on_layout", None)
    monkeypatch.setattr(mini_orb, "_place", lambda: None)
    monkeypatch.setattr(mini_orb, "_place_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "_expand", lambda: None)
    monkeypatch.setattr(mini_orb, "_collapse", lambda generation: None)
    monkeypatch.setattr(mini_orb, "_js_surface", lambda code: None)
    monkeypatch.setattr(mini_orb, "_js_panel", lambda code: None)
    _FakeTimer.instances = []
    monkeypatch.setattr(mini_orb.threading, "Timer", _FakeTimer)
    for name, value in overrides.items():
        monkeypatch.setattr(mini_orb, name, value)


def test_opening_the_box_retracts_the_fan(monkeypatch):
    """The box and the fan are mutually exclusive in the split launcher, so
    their windows never overlap and cannot swallow each other's clicks."""
    _split_state(monkeypatch, radial_open=True, panel_open=False,
                 _panel_hidden=False, _mini_focused=True)

    mini_orb.refresh_panel()

    assert mini_orb.panel_open is True
    assert mini_orb.radial_open is False
    assert len(_FakeTimer.instances) == 1        # the fan's retract timer


def test_opening_the_fan_hides_the_box(monkeypatch):
    _split_state(monkeypatch, radial_open=False, panel_open=True,
                 _panel_hidden=False, _mini_focused=True)

    mini_orb.set_radial(True)

    assert mini_orb.radial_open is True
    assert mini_orb.panel_open is False
    assert mini_orb._panel_hidden is True        # it stays down until asked


def test_moving_between_the_windows_does_not_close_the_box(monkeypatch):
    """The box stays up while any mini window is key; clicking the orb must not
    count as leaving the prompt box."""
    monkeypatch.setattr(mini_orb.threading, "Timer", _FakeTimer)
    monkeypatch.setattr(mini_orb, "_mini_focused", True)
    monkeypatch.setattr(mini_orb, "refresh_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "SPLIT", True)
    monkeypatch.setattr(mini_orb, "_key_windows", set())

    mini_orb.report_focus(True, "panel")
    mini_orb.report_focus(True, "orb")       # the orb takes the keyboard
    mini_orb.report_focus(False, "panel")    # the box blurs

    assert _FakeTimer.instances == []        # nothing is queued to close it
    assert mini_orb._mini_focused is True


def test_returning_to_another_window_cancels_the_close(monkeypatch):
    _FakeTimer.instances = []
    monkeypatch.setattr(mini_orb.threading, "Timer", _FakeTimer)
    monkeypatch.setattr(mini_orb, "_mini_focused", True)
    monkeypatch.setattr(mini_orb, "refresh_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "SPLIT", True)
    monkeypatch.setattr(mini_orb, "_key_windows", set())

    mini_orb.report_focus(True, "orb")
    mini_orb.report_focus(False, "orb")      # every mini window was blurred
    assert len(_FakeTimer.instances) == 1
    timer = _FakeTimer.instances[-1]

    mini_orb.report_focus(True, "panel")     # ...but another one still had it
    assert timer.cancelled is True