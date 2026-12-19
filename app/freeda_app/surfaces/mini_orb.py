"""Freeda launcher orb: window stacking, reasoning panel, quick input and visual modes.

Visual modes (switch with the ◐ button in the reasoning card, or
`set_visual("face")` / `cycle_visual()` from Python):
  orb   the glass globe
  face  Freeda's face: a living node network (afro, hoop earrings, orbit arcs,
        ripple base). Eyes follow the pointer and blink, the mouth moves with
        her voice, and the network lights up per state like the orb does.
Set FREEDA_VISUAL=face to start in face mode.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from freeda_app.paths import assets_dir, repo_root

# ---------------------------------------------------------------------------
# Window levels
# ---------------------------------------------------------------------------
def _desktop_level() -> int:
    try:
        from Quartz import CGWindowLevelForKey, kCGDesktopIconWindowLevelKey  # type: ignore
        return int(CGWindowLevelForKey(kCGDesktopIconWindowLevelKey)) + 1
    except Exception:  # noqa: BLE001
        return -2147483648 + 1 + 20 + 20 + 1


LEVEL_DESKTOP = _desktop_level()
LEVEL_FRONT = 24
LEVEL_ORB = 25
# The fan/prompt-box window sits one level *below* the orb, so it can never be
# raised over the orb by a click and swallow clicks meant for the orb. Both are
# above the ordinary widget stack.
LEVEL_SURFACE = LEVEL_FRONT

_BEHAVIOR = (1 << 0) | (1 << 4) | (1 << 6) | (1 << 8)

STACK_BACK, STACK_ORB, STACK_ALL = 0, 1, 2
STACK_NAMES = {STACK_BACK: "desktop", STACK_ORB: "orb in front", STACK_ALL: "all in front"}

VISUALS = ("orb", "face")

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
window: Any = None
# The launcher can run as three windows (decision 0078). The orb's window is a
# fixed 131 px box that never resizes, so no resize can carry the orb off its
# corner (decision 0075). The fan and the prompt box each get their own window
# too, so opening the box never resizes or overlaps the fan.
surface: Any = None          # the app-fan window
panelwin: Any = None         # the prompt-box (card + quick input) window
# Multi-window launcher (decisions 0075 and 0078). On by default;
# FREEDA_MINI_SPLIT=0 opts out to the single window. `use_split` is called by
# the host once it knows it built the extra windows too.
SPLIT = False
mode: int = STACK_BACK
visual: str = os.environ.get("FREEDA_VISUAL", "orb").strip().lower()
if visual not in VISUALS:
    visual = "orb"
panel_open = False
radial_open = False
# `freeda wake mini` runs this orb alone, with no other widgets to stack.
# Clicking it then keeps the orb in front instead of cycling the window
# layering it would otherwise control for the other widgets.
standalone = False
on_ask: Optional[Callable[[str], Dict[str, Any]]] = None
# Set by the host app to start the apps behind the fan's markers (or raise one
# that is already running); it gets the marker's id and returns the result.
on_app: Optional[Callable[[str], Dict[str, Any]]] = None
# Set by the host app to report which fan apps are open and which one is in
# front, so their markers can highlight and grow; it returns {app id: state}.
on_app_states: Optional[Callable[[], Dict[str, Dict[str, bool]]]] = None
on_layout: Optional[Callable[[], None]] = None
_widgets: Callable[[], List[Tuple[str, Any]]] = lambda: []
_geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None
_surface_geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None
_panel_geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None
_orb_size = 131
_last_place: Optional[Tuple[int, int, int, int]] = None
_surface_shown = False
_last_panel_place: Optional[Tuple[int, int, int, int]] = None
_panel_shown = False
_state = "idle"
_busy = False
_mini_focused = False
# Which mini windows are key right now (two-window launcher, decision 0075).
# Moving between the orb window and the surface window is not a loss of focus.
_key_windows: set = set()
_external_prompt = False
_linger_until = 0.0
# Set when the user hides the prompt box themselves (Ask marker, right click).
# It outranks the automatic rules, so the box stays down until the next toggle
# or the next prompt.
_panel_hidden = False
LINGER_SECONDS = 8.0
# How long the launcher holds the fan-sized window after the fan starts closing,
# so the shrink cannot clip the markers mid-retract. Matches the `.fan-closing`
# timer in PAGE (240 ms) and the panel collapse's own 0.24 s delay.
RADIAL_CLOSE_SECONDS = 0.24
# The launcher grows and shrinks its native window between the orb, panel and fan
# sizes, always anchored bottom-right. Two properties of the frame change decide
# whether the orb holds its screen corner or jumps:
#
# * display: passing True forces the window server to paint immediately, before
#   WebKit has reflowed the page to the new viewport, so the old-size page is
#   drawn into the larger frame with its top-left at the window's top-left and the
#   orb is shown at that corner for a frame. False leaves the paint to the normal
#   display cycle, so the window server moves and rescales the surface it already
#   has under the same bottom-right anchor until WebKit repaints.
# * animate: passing True spreads the frame change over the window's resize
#   animation, but the content stays pinned to the window's top-left for the whole
#   animation, so the orb slides to the top-left and snaps back. The earlier
#   attempt (decision 0069) turned this on and made the jump worse, not better.
#
# So the frame change is applied with display off and animation off. See decision
# 0070.
RESIZE_DISPLAYS = False
RESIZE_ANIMATES = False
_focus_timer: Optional[threading.Timer] = None
_focus_generation = 0
_panel_generation = 0
_radial_generation = 0
_log_lines: List[str] = []
_reply: Tuple[str, bool, bool] = ("", False, False)
_route = ""
_lock = threading.Lock()
_panel_lock = threading.RLock()
_warned: set = set()


def attach(win: Any, widgets: Callable[[], List[Tuple[str, Any]]],
           geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None,
           orb_size: int = 131) -> None:
    global window, _widgets, _geometry, _orb_size
    window, _widgets, _geometry, _orb_size = win, widgets, geometry, orb_size


def attach_surface(win: Any,
                   geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None) -> None:
    """Attach the window that carries the app fan."""
    global surface, _surface_geometry
    surface, _surface_geometry = win, geometry


def attach_panel(win: Any,
                 geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None) -> None:
    """Attach the window that carries the prompt box (card + quick input)."""
    global panelwin, _panel_geometry
    panelwin, _panel_geometry = win, geometry


def current_geometry() -> Optional[Tuple[int, int, int, int]]:
    with _panel_lock:
        if not _geometry:
            return None
        try:
            return _geometry(panel_open, radial_open)
        except TypeError:
            return _geometry(panel_open)


def _eval(win: Any, code: str) -> None:
    if win is None:
        return
    try:
        win.evaluate_js(code)
    except Exception:
        pass


def _js(code: str) -> None:
    """Run JS in the orb window."""
    _eval(window, code)


def _js_surface(code: str) -> None:
    """Run JS in the app-fan window."""
    if SPLIT:
        _eval(surface, code)


def _js_panel(code: str) -> None:
    """Run the prompt-box JS in whichever window owns it."""
    if SPLIT:
        _eval(panelwin, code)
    else:
        _js(code)


def _js_fan(code: str) -> None:
    """Run the app-fan JS in whichever window owns it.

    Split out, the fan is painted by the `surface` page; on the single window the
    one window paints it, so the flag-off path must still receive these calls.
    """
    if SPLIT:
        _eval(surface, code)
    else:
        _js(code)


def _js_all(code: str) -> None:
    """Run JS in every launcher window that exists."""
    _js(code)
    _js_surface(code)
    _eval(panelwin, code)


# ---------------------------------------------------------------------------
# Panel: visibility rules and window geometry
# ---------------------------------------------------------------------------
def _want_panel() -> bool:
    # A hide the user asked for wins over the automatic rules. Otherwise the
    # prompt box follows state, focus and the linger timer. On the single-window
    # launcher the fan and the box can still be up together; in the split
    # launcher they are mutually exclusive (decision 0078).
    if _panel_hidden:
        return False
    return bool(
        _geometry is not None
        and window is not None
        and (_state in ("listening", "thinking", "speaking") or _mini_focused
             or time.monotonic() < _linger_until)
    )


def _want_surface() -> bool:
    """The fan window is only up while the app fan is showing."""
    return bool(radial_open)


def _want_panel_window() -> bool:
    """The prompt-box window is only up while the box is showing."""
    return bool(panel_open)


def use_split(on: bool) -> None:
    """Run the launcher as several windows: a fixed orb, a fan and the box."""
    global SPLIT
    SPLIT = bool(on)


def _place() -> None:
    """Fit the launcher to the current panel/fan state."""
    if SPLIT and (surface is not None or panelwin is not None):
        _place_surface()
        _place_panel()
    else:
        _place_single()


def _place_single() -> None:
    """Fit the launcher window to the current panel/fan state.

    Identical rects are skipped: the panel/fan toggles ask to settle more than
    once, and each real resize makes the webview reflow and repaint the orb, so
    re-asserting the same frame only adds flicker.
    """
    global _last_place
    if window is None or _geometry is None:
        return
    try:
        x, y, w, h = _geometry(panel_open, radial_open)
    except TypeError:
        x, y, w, h = _geometry(panel_open)
    rect = (int(x), int(y), int(w), int(h))

    def work() -> None:
        global _last_place
        if rect == _last_place:
            return
        try:
            # One native frame change, anchored bottom-right, with both the
            # synchronous display and the resize animation off (RESIZE_DISPLAYS,
            # RESIZE_ANIMATES) so the orb keeps its screen corner instead of being
            # painted at the window's top-left or sliding there.
            try:
                ns = _ns_window(window)
                if ns is None:
                    raise RuntimeError("native window unavailable")
                from AppKit import NSMakeRect, NSScreen  # type: ignore
                screen = NSScreen.screens()[0].frame()
                cocoa_y = screen.origin.y + screen.size.height - (y + h)
                ns.setFrame_display_animate_(
                    NSMakeRect(screen.origin.x + x, cocoa_y, w, h),
                    RESIZE_DISPLAYS, RESIZE_ANIMATES,
                )
            except Exception:
                window.resize(w, h)
                window.move(x, y)
            _last_place = rect

        except Exception as exc:
            print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)

    _on_main(work)


def _place_surface() -> None:
    """Fit the app-fan window to the current state.

    The orb window never resizes (decision 0075); this window grows only for the
    fan, always anchored bottom-right, and is ordered out while the fan is down,
    so it never blocks clicks at rest. The prompt box has its own window
    (decision 0078), so opening the box never resizes this one.
    """
    global _last_place, _surface_shown
    if surface is None or _surface_geometry is None:
        return
    try:
        x, y, w, h = _surface_geometry(False, radial_open)
    except TypeError:
        x, y, w, h = _surface_geometry(False)
    rect = (int(x), int(y), int(w), int(h))
    shown = _want_surface()

    def work() -> None:
        global _last_place, _surface_shown
        ns = _ns_window(surface)
        if not shown:
            if ns is not None:
                try:
                    ns.orderOut_(None)
                except Exception:
                    pass
            # An ordered-out window cannot hold key focus; dropping it here means
            # a missing blur event cannot keep the prompt box "focused".
            _key_windows.discard("surface")
            _surface_shown = False
            _last_place = None      # force a refit on the next show
            return
        if ns is not None:
            try:
                if rect != _last_place or not _surface_shown:
                    from AppKit import NSMakeRect, NSScreen  # type: ignore
                    screen = NSScreen.screens()[0].frame()
                    cocoa_y = screen.origin.y + screen.size.height - (y + h)
                    ns.setFrame_display_animate_(
                        NSMakeRect(screen.origin.x + x, cocoa_y, w, h),
                        RESIZE_DISPLAYS, RESIZE_ANIMATES,
                    )
                ns.setCollectionBehavior_(_BEHAVIOR)
                ns.setLevel_(LEVEL_SURFACE)
                ns.orderFrontRegardless()
            except Exception as exc:
                print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)
                return
        else:
            try:
                if rect != _last_place:
                    surface.resize(w, h)
                    surface.move(x, y)
                surface.show()
            except Exception as exc:
                print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)
                return
        _last_place = rect
        _surface_shown = True
        # The orb shares the surface's bottom-right corner and must stay above
        # it, so the card and the markers never paint over it.
        orb = _ns_window(window)
        if orb is not None:
            try:
                orb.setLevel_(LEVEL_ORB)
                orb.orderFrontRegardless()
            except Exception:
                pass

    _on_main(work)


def _place_panel() -> None:
    """Fit the prompt-box window to the current state.

    The card and the quick input live here, separate from the fan and the orb
    (decision 0078). The window is ordered out while the box is down, so it
    never blocks clicks at rest, and it never overlaps the fan because the two
    are mutually exclusive (opening one closes the other).
    """
    global _last_panel_place, _panel_shown
    if panelwin is None or _panel_geometry is None:
        return
    try:
        x, y, w, h = _panel_geometry()
    except TypeError:
        x, y, w, h = _panel_geometry(panel_open)
    rect = (int(x), int(y), int(w), int(h))
    shown = _want_panel_window()

    def work() -> None:
        global _last_panel_place, _panel_shown
        ns = _ns_window(panelwin)
        if not shown:
            if ns is not None:
                try:
                    ns.orderOut_(None)
                except Exception:
                    pass
            _key_windows.discard("panel")
            _panel_shown = False
            _last_panel_place = None      # force a refit on the next show
            return
        if ns is not None:
            try:
                if rect != _last_panel_place or not _panel_shown:
                    from AppKit import NSMakeRect, NSScreen  # type: ignore
                    screen = NSScreen.screens()[0].frame()
                    cocoa_y = screen.origin.y + screen.size.height - (y + h)
                    ns.setFrame_display_animate_(
                        NSMakeRect(screen.origin.x + x, cocoa_y, w, h),
                        RESIZE_DISPLAYS, RESIZE_ANIMATES,
                    )
                ns.setCollectionBehavior_(_BEHAVIOR)
                ns.setLevel_(LEVEL_SURFACE)
                ns.orderFrontRegardless()
            except Exception as exc:
                print(f"[panel] could not resize the prompt-box window: {type(exc).__name__}: {exc}", flush=True)
                return
        else:
            try:
                if rect != _last_panel_place:
                    panelwin.resize(w, h)
                    panelwin.move(x, y)
                panelwin.show()
            except Exception as exc:
                print(f"[panel] could not resize the prompt-box window: {type(exc).__name__}: {exc}", flush=True)
                return
        _last_panel_place = rect
        _panel_shown = True
        # The orb must stay above the box, so the card never paints over it.
        orb = _ns_window(window)
        if orb is not None:
            try:
                orb.setLevel_(LEVEL_ORB)
                orb.orderFrontRegardless()
            except Exception:
                pass

    _on_main(work)


def _expand() -> None:
    _js_panel(f"setLog({json.dumps(_log_lines)})")
    _js_panel(f"setReply({json.dumps(_reply[0])}, {json.dumps(_reply[1])}, {json.dumps(_reply[2])})")
    _js_panel(f"setBusy({json.dumps(_busy)})")
    _js_panel(f"setRoute({json.dumps(_route)})")
    _js_panel(f"setState({json.dumps(_state)})")
    _js_panel("setPanel(true)")


def _finish_collapse(generation: int) -> None:
    with _panel_lock:
        if not panel_open and generation == _panel_generation:
            _place()


def _finish_radial_close(generation: int) -> None:
    # The fan retracts over ~.2 s; only refit the window to the orb once the
    # markers are home, so the shrink cannot clip them mid-flight. A reopen
    # before the timer fires bumps the generation, so the stale shrink is
    # dropped instead of racing the growing window.
    with _panel_lock:
        if not radial_open and generation == _radial_generation:
            _place()


def _collapse(generation: int) -> None:
    # The panel can close while the fan is still up, so the card has to be taken
    # down and the window refitted to the fan alone.
    _js_panel("setPanel(false)")
    timer = threading.Timer(0.24, _finish_collapse, args=(generation,))
    timer.daemon = True
    timer.start()


def refresh_panel() -> None:
    global panel_open, _panel_generation
    with _panel_lock:
        want = _want_panel()
        if want == panel_open:
            return
        panel_open = want
        _panel_generation += 1
        if on_layout:
            threading.Thread(target=on_layout, daemon=True).start()
        generation = _panel_generation
        if want:
            if SPLIT:
                # The box and the fan have separate windows (decision 0078);
                # opening the box retracts the fan so the two never overlap.
                if radial_open:
                    set_radial(False)
                _place_panel()
            else:
                _place()
            _expand()
        else:
            _collapse(generation)
        if radial_open:
            _place()


def set_radial(opened: bool) -> bool:
    """Show or hide the decorative app fan around the mini orb."""
    global radial_open, _radial_generation, _panel_hidden
    opened = bool(opened)
    with _panel_lock:
        if opened == radial_open:
            return radial_open
        radial_open = opened
        _radial_generation += 1
        generation = _radial_generation
        if opened and SPLIT:
            # The box and the fan are mutually exclusive (decision 0078): the
            # fan takes the screen alone, so the box stays down until asked.
            _panel_hidden = True
    _js_fan(f"setRadial({json.dumps(opened)})")
    refresh_panel()
    if opened:
        _place()
    else:
        # Keep the window at fan size while the markers retract, then refit to
        # the orb: resizing in the same tick clipped the outer markers (see
        # decision 0065). The panel collapse defers its refit the same way.
        timer = threading.Timer(RADIAL_CLOSE_SECONDS, _finish_radial_close, args=(generation,))
        timer.daemon = True
        timer.start()
    return radial_open


def toggle_radial() -> bool:
    return set_radial(not radial_open)


def toggle_panel() -> bool:
    """Flip the prompt box at the user's request (Ask marker, right click).

    Opening counts as an explicit request, so the box shows even when the
    automatic rules alone would not have brought it up; hiding it sticks until
    the next toggle or the next prompt.
    """
    global _panel_hidden
    with _panel_lock:
        opening = not panel_open
        _panel_hidden = not opening
    if opening:
        set_mini_focus(True)
        if SPLIT:
            focus_input()
    else:
        refresh_panel()
    return opening


# ---------------------------------------------------------------------------
# Orb state, activity log, input
# ---------------------------------------------------------------------------
def set_state(name: str) -> None:
    global _state, _linger_until
    if name not in ("idle", "listening", "thinking", "speaking"):
        return
    with _panel_lock:
        _state = name
        linger = name == "idle" and _external_prompt
        if linger:
            _linger_until = time.monotonic() + LINGER_SECONDS
    if linger:
        timer = threading.Timer(LINGER_SECONDS, refresh_panel)
        timer.daemon = True
        timer.start()
    _js_all(f"setState({json.dumps(name)})")
    refresh_panel()


def set_visual(name: str) -> str:
    """Switch Freeda's look ("orb" or "face"). Returns the active look."""
    global visual
    name = (name or "").strip().lower()
    if name in VISUALS:
        visual = name
        _js_all(f"setVisual({json.dumps(visual)})")
    return visual


def cycle_visual() -> str:
    nxt = VISUALS[(VISUALS.index(visual) + 1) % len(VISUALS)]
    print(f"[look] {nxt}", flush=True)
    return set_visual(nxt)


def begin_prompt(source: str) -> None:
    global _external_prompt, _linger_until, _panel_hidden
    with _panel_lock:
        _external_prompt = source != "mini"
        _linger_until = 0.0
        # A new prompt brings the box back if the user had hidden it.
        _panel_hidden = False


def set_log(lines: List[str]) -> None:
    global _log_lines
    _log_lines = list(lines)
    if panel_open:
        _js_panel(f"setLog({json.dumps(_log_lines)})")


def set_reply(text: str, error: bool = False, is_html: bool = False) -> None:
    global _reply
    _reply = (text or "", bool(error), bool(is_html))
    if panel_open:
        _js_panel(f"setReply({json.dumps(_reply[0])}, {json.dumps(_reply[1])}, {json.dumps(_reply[2])})")


def set_route(label: str) -> None:
    global _route
    _route = label or ""
    if panel_open:
        _js_panel(f"setRoute({json.dumps(_route)})")


def set_busy(on: bool) -> None:
    global _busy
    _busy = bool(on)
    if panel_open:
        _js_panel(f"setBusy({json.dumps(_busy)})")


def set_mini_focus(on: bool) -> None:
    global _mini_focused, _focus_timer, _focus_generation
    with _panel_lock:
        _focus_generation += 1
        generation = _focus_generation
        if _focus_timer is not None:
            _focus_timer.cancel()
            _focus_timer = None
        if on:
            _mini_focused = True
            refresh_panel()
        else:
            _focus_timer = threading.Timer(0.25, _finish_focus_loss, args=(generation,))
            _focus_timer.daemon = True
            _focus_timer.start()


def activate(who: str = "orb") -> None:
    """A press on the launcher: bring the prompt box up."""
    _key_windows.add(who)
    set_mini_focus(True)


def report_focus(on: bool, who: str = "orb") -> None:
    """Track which mini window holds key focus, without opening the box.

    The box is opened by a press (``set_mini_focus``), not by focus itself, so
    clicking the orb must not raise it. Moving between the orb window and the
    surface window is not a loss of focus, so the box stays up while either one
    is key (two-window launcher, decision 0075).
    """
    global _focus_timer, _focus_generation
    with _panel_lock:
        if on:
            _key_windows.add(who)
            if _focus_timer is not None:
                _focus_timer.cancel()
                _focus_timer = None
            return
        _key_windows.discard(who)
        if _key_windows:
            return
        _focus_generation += 1
        generation = _focus_generation
        if _focus_timer is not None:
            _focus_timer.cancel()
        _focus_timer = threading.Timer(0.25, _finish_focus_loss, args=(generation,))
        _focus_timer.daemon = True
        _focus_timer.start()


def _finish_focus_loss(generation: int) -> None:
    global _mini_focused, _focus_timer
    with _panel_lock:
        if generation != _focus_generation:
            return
        _mini_focused = False
        _focus_timer = None
        refresh_panel()


def on_loaded() -> None:
    """Wire the orb page after it loads."""
    _js(f"setOrbSize({int(_orb_size)})")
    _js(f"setVisual({json.dumps(visual)})")
    _js(f"setState({json.dumps(_state)})")


def on_surface_loaded() -> None:
    """Wire the app-fan page after it loads."""
    _js_surface(f"setOrbSize({int(_orb_size)})")
    _js_surface(f"setVisual({json.dumps(visual)})")
    _js_surface(f"setState({json.dumps(_state)})")
    _js_surface(f"setRadial({json.dumps(radial_open)})")
    _place()


def on_panel_loaded() -> None:
    """Wire the prompt-box page after it loads."""
    _js_panel(f"setOrbSize({int(_orb_size)})")
    _js_panel(f"setVisual({json.dumps(visual)})")
    _js_panel(f"setState({json.dumps(_state)})")
    _js_panel(f"setLog({json.dumps(_log_lines)})")
    _js_panel(f"setReply({json.dumps(_reply[0])}, {json.dumps(_reply[1])}, {json.dumps(_reply[2])})")
    _js_panel(f"setBusy({json.dumps(_busy)})")
    _js_panel(f"setRoute({json.dumps(_route)})")
    _js_panel(f"setPanel({json.dumps(panel_open)})")
    _place()


# ---------------------------------------------------------------------------
# Native window access
# ---------------------------------------------------------------------------
def _on_main(fn: Callable[[], None]) -> None:
    try:
        from PyObjCTools import AppHelper  # type: ignore
        AppHelper.callAfter(fn)
    except Exception:
        fn()


def _ns_window(win: Any) -> Any:
    if win is None:
        return None
    try:
        native = getattr(win, "native", None)
        for cand in (native, getattr(native, "window", None)):
            if cand is None:
                continue
            if callable(cand) and not hasattr(cand, "setLevel_"):
                cand = cand()
            if cand is not None and hasattr(cand, "setLevel_"):
                return cand
    except Exception:
        pass
    try:
        from AppKit import NSApplication  # type: ignore
        for w in NSApplication.sharedApplication().windows():
            if str(w.title()) == str(getattr(win, "title", "")):
                return w
    except Exception:
        pass
    title = str(getattr(win, "title", "?"))
    if title not in _warned:
        _warned.add(title)
        print(f"[stack] could not find the native window for {title!r}", flush=True)
    return None


def raise_window(win: Any, level: int = LEVEL_ORB + 1) -> None:
    """Lift a non-stacked window (the workspace) above the widget stack."""
    def work() -> None:
        ns = _ns_window(win)
        if ns is None:
            return
        try:
            ns.setCollectionBehavior_(_BEHAVIOR)
            ns.setLevel_(level)
            ns.makeKeyAndOrderFront_(None)
            ns.orderFrontRegardless()
        except Exception:  # noqa: BLE001
            pass
    _on_main(work)


def apply(new_mode: int) -> None:
    global mode
    with _lock:
        mode = new_mode

    def work() -> None:
        for name, win in _widgets():
            ns = _ns_window(win)
            if ns is None:
                continue
            front = new_mode == STACK_ALL or (new_mode == STACK_ORB and name == "orb")
            ns.setCollectionBehavior_(_BEHAVIOR)
            ns.setLevel_(LEVEL_FRONT if front else LEVEL_DESKTOP)
            if front:
                ns.orderFrontRegardless()
        mini = _ns_window(window)
        if mini is not None:
            mini.setCollectionBehavior_(_BEHAVIOR)
            mini.setLevel_(LEVEL_ORB)
            mini.orderFrontRegardless()
        if new_mode != STACK_BACK:
            try:
                from AppKit import NSApplication  # type: ignore
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except Exception:
                pass

    _on_main(work)
    refresh_panel()


def cycle() -> int:
    nxt = (mode + 1) % 3
    print(f"[stack] {STACK_NAMES[nxt]}", flush=True)
    apply(nxt)
    return nxt


def focus_input() -> None:
    """Put the caret in the prompt box, raising the window that owns it."""
    target = panelwin if (SPLIT and panelwin is not None) else window

    if SPLIT:
        # Focus the input before the window is raised, so the caret is already
        # in place when the window becomes key.
        _js_panel("var q = document.getElementById('q'); if (q) q.focus();")

    def work() -> None:
        try:
            from AppKit import NSApplication  # type: ignore
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        except Exception:
            pass
        ns = _ns_window(target)
        if ns is not None:
            try:
                ns.makeKeyAndOrderFront_(None)
            except Exception:
                pass
    _on_main(work)


class Api:
    def toggle(self) -> None:
        if standalone:
            # Only the orb exists here, so a click just brings it forward
            # rather than cycling the layering of the other widgets.
            focus_input()
            return
        cycle()

    def toggle_radial(self) -> bool:
        return toggle_radial()

    def toggle_panel(self) -> bool:
        return toggle_panel()

    def ask(self, text: str) -> Dict[str, Any]:
        if on_ask is None:
            return {"reply": "", "error": "Freeda isn't ready yet."}
        return on_ask(text)

    def run_app(self, name: str) -> Dict[str, Any]:
        """Open one of the fan's apps, or raise it if it is already up."""
        if on_app is None:
            return {"app": name, "open": False, "error": "Apps aren't wired up here."}
        try:
            return on_app(name)
        except Exception as exc:  # noqa: BLE001
            print(f"[apps] {name} failed: {type(exc).__name__}: {exc}", flush=True)
            return {"app": name, "open": False, "error": str(exc)}

    def app_states(self) -> Dict[str, Dict[str, bool]]:
        """Which fan apps are open, and which one is in front (for the markers)."""
        if on_app_states is None:
            return {}
        try:
            return on_app_states()
        except Exception as exc:  # noqa: BLE001
            print(f"[apps] state check failed: {type(exc).__name__}: {exc}", flush=True)
            return {}

    def focus_input(self) -> None:
        focus_input()

    def focus_changed(self, on: bool, who: str = "orb") -> None:
        if SPLIT:
            report_focus(bool(on), who)
        else:
            set_mini_focus(bool(on))

    def activate(self, who: str = "orb") -> None:
        activate(who)

    def cycle_visual(self) -> str:
        return cycle_visual()

    def set_visual(self, name: str) -> str:
        return set_visual(name)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
_PAGE = (assets_dir() / "mini_orb.html").read_text(encoding="utf-8")


def _role_page(role: str) -> str:
    page = _PAGE.replace("__MINI_ROLE__", role)
    # With no icon the placeholder stays, and the page's own guard falls back to
    # the drawn glyph (decision 0076).
    if _face_uri:
        page = page.replace("__FREEDA_FACE__", _face_uri)
    return page


# The launcher's Dock icon as a data URI, for the fan's Freeda marker. Empty
# until the host calls `configure_face` (decision 0076).
_face_uri = ""


def _rebuild_pages() -> None:
    global SINGLE_PAGE, ORB_PAGE, ORBCARD_PAGE, SURFACE_PAGE, PANEL_PAGE, PAGE
    SINGLE_PAGE = _role_page("single")
    ORB_PAGE = _role_page("orb")
    ORBCARD_PAGE = _role_page("orbcard")
    SURFACE_PAGE = _role_page("surface")
    PANEL_PAGE = _role_page("panel")
    PAGE = SINGLE_PAGE


def configure_face(data_uri: str) -> None:
    """Give the fan's Freeda marker the launcher's own Dock icon.

    The page is a template, so the icon is injected once, before any window is
    created from it. An empty string leaves the marker's drawn fallback.
    """
    global _face_uri
    _face_uri = data_uri or ""
    _rebuild_pages()


# The same document in its four roles (see the script's ROLE block). The
# default launcher is still the single window, unchanged (decisions 0075, 0078).
SINGLE_PAGE = _role_page("single")
ORB_PAGE = _role_page("orb")
ORBCARD_PAGE = _role_page("orbcard")
SURFACE_PAGE = _role_page("surface")
PANEL_PAGE = _role_page("panel")
PAGE = SINGLE_PAGE
