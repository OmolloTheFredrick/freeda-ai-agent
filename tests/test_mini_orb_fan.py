"""Structural guards for the launcher orb's app fan (Phase 5 — smoother fan).

The fan is CSS/JS inside ``mini_orb.PAGE``. These tests pin the two smoothness
rules this phase adds:

* a resize that lands right after the fan opens must not rebuild the markers
  (rebuilding snaps them onto the arc and restarts the entrance), and
* closing retracts fast and unstaggered so it matches the window shrinking.
"""
from __future__ import annotations

import re

from freeda_app.surfaces import mini_orb


def _page() -> str:
    return mini_orb.PAGE


def _between(src: str, start: str, end: str) -> str:
    i = src.index(start)
    j = src.index(end, i)
    return src[i:j]


def _radial_ids() -> list[str]:
    """The app ids in the fan's ``RADIAL_APPS``, in order."""
    block = _between(_page(), "const RADIAL_APPS", "];")
    return re.findall(r"id: '([a-z]+)'", block)


def test_fan_closing_transition_is_fast_and_unstaggered():
    page = _page()
    assert "body.fan-closing .radial-app" in page
    rule = _between(page, "body.fan-closing .radial-app", "}")
    assert "transition-delay: 0s" in rule
    assert ".2s" in rule  # shorter than the .48s entrance


def test_render_reuses_markers_instead_of_rebuilding():
    page = _page()
    fn = _between(page, "function renderRadialApps()", "\n}")
    assert "root.textContent = ''" not in fn
    assert "root.children.length === RADIAL_APPS.length" in fn
    assert "radialButton(app)" in fn


def test_close_marks_the_fan_closing_then_removes_it():
    page = _page()
    fn = _between(page, "function setRadial(on)", "\n}")
    assert "classList.add('fan-closing')" in fn
    assert "classList.remove('fan-closing')" in fn
    assert "classList.remove('radial-open')" in fn
    assert "fanCloseTimer" in page


def test_open_still_staggers_and_settles():
    page = _page()
    fn = _between(page, "function setRadial(on)", "\n}")
    assert "classList.toggle('radial-open', true)" in fn
    assert "fan-settled" in fn
    # The entrance itself is unchanged: staggered, with the spring curve.
    assert "transition-delay: calc(var(--stagger) * 32ms)" in page
    assert "cubic-bezier(.2,.85,.25,1.2)" in page


def test_marker_click_wiring_is_built_once():
    page = _page()
    fn = _between(page, "function radialButton(app)", "\n}")
    assert "togglePrompt()" in fn   # Ask
    assert "runApp(app.id)" in fn   # the app markers


def test_open_builds_the_markers_before_showing_the_fan():
    """The rest state must exist first, or the first open after launch snaps."""
    fn = _between(_page(), "function setRadial(on)", "\n}")
    assert fn.index("renderRadialApps()") < fn.index("radial-open")


def test_the_native_resize_does_not_force_display_or_animate(monkeypatch):
    """The frame change must not force a synchronous paint (`display=False`) and
    must not animate: a forced display paints the stale page at the window's
    top-left for a frame, and an animated resize keeps the content pinned to that
    corner for the whole animation, so the orb slides there and snaps back. Both
    were the reported jump; see decision 0070."""
    import sys
    import types

    calls: list = []

    class FakeNS:
        def setFrame_display_animate_(self, rect, display, animate):
            calls.append((display, animate))

    screen = types.SimpleNamespace(
        origin=types.SimpleNamespace(x=0, y=0),
        size=types.SimpleNamespace(width=1000, height=1000),
    )
    fake_appkit = types.ModuleType("AppKit")
    fake_appkit.NSMakeRect = lambda x, y, w, h: (x, y, w, h)
    fake_appkit.NSScreen = types.SimpleNamespace(
        screens=lambda: [types.SimpleNamespace(frame=lambda: screen)]
    )
    monkeypatch.setitem(sys.modules, "AppKit", fake_appkit)

    monkeypatch.setattr(mini_orb, "window", object())
    monkeypatch.setattr(mini_orb, "_geometry", lambda p, r=False: (10, 20, 380, 380))
    monkeypatch.setattr(mini_orb, "_last_place", None)
    monkeypatch.setattr(mini_orb, "_on_main", lambda fn: fn())
    monkeypatch.setattr(mini_orb, "_ns_window", lambda w: FakeNS())

    assert mini_orb.RESIZE_DISPLAYS is False
    assert mini_orb.RESIZE_ANIMATES is False
    mini_orb._place()
    assert calls == [(False, False)]


class _FakeTimer:
    """Capture the fan-close timer instead of running it on a real thread."""

    instances: list = []

    def __init__(self, interval, fn, args=()):
        self.interval, self.fn, self.args = interval, fn, args
        self.daemon = False
        _FakeTimer.instances.append(self)

    def start(self) -> None:
        pass


def _isolate_radial(monkeypatch, placed):
    _FakeTimer.instances = []
    monkeypatch.setattr(mini_orb, "radial_open", False)
    monkeypatch.setattr(mini_orb, "_js", lambda *_a, **_k: None)
    monkeypatch.setattr(mini_orb, "refresh_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "_place", lambda: placed.append(True))
    monkeypatch.setattr(mini_orb.threading, "Timer", _FakeTimer)


def test_fan_close_holds_the_window_then_refits_after_the_retract(monkeypatch):
    placed: list = []
    _isolate_radial(monkeypatch, placed)

    mini_orb.set_radial(True)
    assert placed == [True]                 # opening refits the window at once
    assert mini_orb.radial_open is True

    placed.clear()
    mini_orb.set_radial(False)
    assert placed == []                     # closing does not resize yet
    assert len(_FakeTimer.instances) == 1
    assert _FakeTimer.instances[0].interval == mini_orb.RADIAL_CLOSE_SECONDS

    _FakeTimer.instances[0].fn(*_FakeTimer.instances[0].args)  # after the retract
    assert placed == [True]                 # now the window refits to the orb


def test_a_reopen_cancels_the_pending_fan_shrink(monkeypatch):
    placed: list = []
    _isolate_radial(monkeypatch, placed)

    mini_orb.set_radial(True)
    mini_orb.set_radial(False)              # a stale shrink is queued
    stale = _FakeTimer.instances[-1]

    placed.clear()
    mini_orb.set_radial(True)               # reopen bumps the generation
    assert placed == [True]                 # the reopen refits immediately

    stale.fn(*stale.args)                   # the old timer fires late...
    assert placed == [True]                 # ...and is dropped, not resized again


# ---------------------------------------------------------------------------
# The app set and its spread (decision 0100)
# ---------------------------------------------------------------------------
def test_the_fan_carries_the_ide_and_github_apps():
    ids = _radial_ids()
    assert "ide" in ids
    assert "github" in ids


def test_fan_markers_match_the_registered_apps():
    """Every shared app has a marker, and no marker is a dead button: the fan's
    live ids are Ask, the launchable apps and the Freeda orb."""
    from freeda_app.surfaces import freeda

    ids = _radial_ids()
    live = [i for i in ids if i != "ask"]
    assert set(live) == set(freeda.MINI_APP_SCRIPTS) | {"orb"}


def test_the_fan_spreads_the_markers_over_a_wide_arc():
    """The fan gained two apps, so it is spread over a wider arc at a longer
    radius: neighbours keep a clear gap instead of bunching up."""
    import math

    page = _page()
    span = float(re.search(r"const step = ([0-9.]+) /", page).group(1))
    radius_factor = float(re.search(r"const radius = orb \* ([0-9.]+)", page).group(1))
    start = float(re.search(r"const angle = \((-?[0-9.]+) \+ i \* step\)", page).group(1))

    assert span >= 88 and radius_factor >= 1.9

    n = len(_radial_ids())
    radius = 131 * radius_factor              # the orb's default size
    gap = radius * math.radians(span / (n - 1))
    assert gap >= 40, f"neighbour gap {gap:.1f}px is too tight for {n} markers"
    # Keep the arc inside the fan window's upper-left quadrant.
    assert -180 <= start < -90 and start + span <= -80