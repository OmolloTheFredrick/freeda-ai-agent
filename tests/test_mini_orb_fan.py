"""Structural guards for the launcher orb's app fan (Phase 5 — smoother fan).

The fan is CSS/JS inside ``mini_orb.PAGE``. These tests pin the two smoothness
rules this phase adds:

* a resize that lands right after the fan opens must not rebuild the markers
  (rebuilding snaps them onto the arc and restarts the entrance), and
* closing retracts fast and unstaggered so it matches the window shrinking.
"""
from __future__ import annotations

import mini_orb


def _page() -> str:
    return mini_orb.PAGE


def _between(src: str, start: str, end: str) -> str:
    i = src.index(start)
    j = src.index(end, i)
    return src[i:j]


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