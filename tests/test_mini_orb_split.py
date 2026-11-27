"""Guards for the two-window launcher (decision 0075).

The launcher can run as one window (default) or as two: a fixed-size orb window
that never resizes, and a surface window that carries the app fan and the prompt
box. The orb must never be carried by a resize, and the flag-off path must stay
the single window it has always been.
"""
from __future__ import annotations

import sys
import types

import pytest

import mini_orb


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


def test_the_two_roles_share_one_page():
    assert "__MINI_ROLE__" not in mini_orb.PAGE
    assert 'MINI_ROLE = "single"' in mini_orb.PAGE
    assert 'MINI_ROLE = "orb"' in mini_orb.ORB_PAGE
    assert 'MINI_ROLE = "surface"' in mini_orb.SURFACE_PAGE


def test_the_orb_page_paints_no_box_and_the_surface_paints_no_orb():
    orb, surface = mini_orb.ORB_PAGE, mini_orb.SURFACE_PAGE
    # The orb window hides the wide surfaces that used to be rescaled with it.
    assert "body.orb-only #panel" in orb
    assert "body.orb-only #radial-apps" in orb
    # The surface window hides the orb; the orb lives in its own window.
    assert "body.surface-only #orbbox" in surface


def test_the_link_is_drawn_to_the_orb_window_when_split():
    page = mini_orb.SURFACE_PAGE
    assert "function orbRect()" in page
    assert "if (!IS_SURFACE) return cv.getBoundingClientRect();" in page
    # The surface has no orb canvas, so it must not hit-test one.
    assert "if (IS_SURFACE) return false;" in page


def test_panel_js_follows_the_window_that_owns_the_panel(monkeypatch):
    orb: list = []
    surface: list = []
    monkeypatch.setattr(mini_orb, "_js", lambda code: orb.append(code))
    monkeypatch.setattr(mini_orb, "_js_surface", lambda code: surface.append(code))

    mini_orb._js_panel("setPanel(true)")
    assert orb == ["setPanel(true)"]
    assert surface == []

    orb.clear()
    mini_orb.use_split(True)
    mini_orb._js_panel("setRadial(true)")
    assert orb == []
    assert surface == ["setRadial(true)"]


def test_split_resizes_only_the_surface_and_leaves_the_orb_alone(monkeypatch):
    """The whole point: the orb's window must never take a frame change, so it
    cannot be painted at the window's top-left for a frame (decision 0070)."""
    _fake_appkit(monkeypatch)
    orb_win, surface_win = object(), object()
    orb_ns, surface_ns = _FakeNS(), _FakeNS()
    monkeypatch.setattr(mini_orb, "window", orb_win)
    monkeypatch.setattr(mini_orb, "surface", surface_win)
    monkeypatch.setattr(mini_orb, "_geometry", lambda *a: (10, 20, 131, 131))
    monkeypatch.setattr(mini_orb, "_surface_geometry", lambda *a: (10, 20, 641, 380))
    monkeypatch.setattr(
        mini_orb, "_ns_window",
        lambda w: orb_ns if w is orb_win else surface_ns,
    )
    monkeypatch.setattr(mini_orb, "_on_main", lambda fn: fn())
    monkeypatch.setattr(mini_orb, "_last_place", None)
    monkeypatch.setattr(mini_orb, "_surface_shown", False)
    monkeypatch.setattr(mini_orb, "panel_open", True)
    monkeypatch.setattr(mini_orb, "radial_open", True)

    mini_orb.use_split(True)
    mini_orb._place()

    assert orb_ns.frames == []                       # the orb never resizes
    assert surface_ns.frames == [((10, 600, 641, 380), False, False)]
    assert orb_ns.ordered_in >= 1                    # the orb stays in front
    assert orb_ns.level == mini_orb.LEVEL_ORB


def test_the_surface_is_hidden_while_nothing_is_showing(monkeypatch):
    _fake_appkit(monkeypatch)
    surface_win = object()
    surface_ns = _FakeNS()
    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "surface", surface_win)
    monkeypatch.setattr(mini_orb, "_surface_geometry", lambda *a: (10, 20, 380, 380))
    monkeypatch.setattr(mini_orb, "_ns_window", lambda w: surface_ns)
    monkeypatch.setattr(mini_orb, "_on_main", lambda fn: fn())
    monkeypatch.setattr(mini_orb, "_last_place", None)
    monkeypatch.setattr(mini_orb, "_surface_shown", True)
    monkeypatch.setattr(mini_orb, "panel_open", False)
    monkeypatch.setattr(mini_orb, "radial_open", False)

    mini_orb.use_split(True)
    mini_orb._place()

    assert surface_ns.ordered_out >= 1
    assert surface_ns.frames == []                   # only the frame change waits
    assert mini_orb._surface_shown is False
    assert mini_orb._last_place is None              # next show refits


def test_the_flag_off_path_still_resizes_the_single_window(monkeypatch):
    _fake_appkit(monkeypatch)
    win_ns = _FakeNS()
    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "surface", None)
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


def test_moving_between_the_two_windows_does_not_close_the_box(monkeypatch):
    """The panel stays up while either mini window is key; clicking the orb must
    not count as leaving the prompt box."""
    _FakeTimer.instances = []
    monkeypatch.setattr(mini_orb.threading, "Timer", _FakeTimer)
    monkeypatch.setattr(mini_orb, "_mini_focused", True)
    monkeypatch.setattr(mini_orb, "refresh_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "SPLIT", True)
    monkeypatch.setattr(mini_orb, "_key_windows", set())

    mini_orb.report_focus(True, "surface")
    mini_orb.report_focus(True, "orb")       # the orb takes the keyboard
    mini_orb.report_focus(False, "surface")  # the surface blurs

    assert _FakeTimer.instances == []        # nothing is queued to close it
    assert mini_orb._mini_focused is True


def test_returning_to_the_other_window_cancels_the_close(monkeypatch):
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

    mini_orb.report_focus(True, "surface")   # ...but the other one still had it
    assert timer.cancelled is True
