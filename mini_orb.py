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
# Stackable widgets the user minimized (e.g. the large orb): `apply()` must not
# order them back to the front while they are tucked away.
_minimized: set = set()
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


def hide_panel() -> bool:
    """Hide the prompt box at the user's request. Returns True if it was up."""
    global _panel_hidden
    with _panel_lock:
        if not panel_open:
            return False
        _panel_hidden = True
    refresh_panel()
    return True


def dismiss() -> bool:
    """Close whatever the launcher has open (box first, then the fan).

    Bound to Escape in every launcher window, so it works whichever window
    holds the keyboard. Returns True if something was closed.
    """
    closed = hide_panel()
    if radial_open:
        set_radial(False)
        closed = True
    return closed


def orb_click() -> str:
    """The orb's left click: dismiss-first, so one click always does the obvious thing.

    1. the prompt box is up  -> close it
    2. otherwise             -> flip the app fan
    The box is opened explicitly (Ask marker, right click), never by this click.
    """
    if hide_panel():
        return "panel-closed"
    return "fan-open" if toggle_radial() else "fan-closed"


def enable_first_mouse() -> bool:
    """Let the first click on a launcher window reach the page.

    macOS spends the first click on a window that is not key just making it
    key, unless the view answers YES to ``acceptsFirstMouse:``. pywebview's
    WKWebView subclass does not, so the orb needed one click to take focus and a
    second to act, and again every time the prompt box or the fan had taken key
    status. Call once at startup, before ``webview.start``. Only the launcher
    windows ("Freeda Launcher*") and the large orb ("Freeda") opt in; the other
    widgets behave as before.
    """
    try:
        import objc  # type: ignore
        from webview.platforms import cocoa  # type: ignore
        host = cocoa.BrowserView.WebKitHost

        def acceptsFirstMouse_(self, event):  # noqa: N802
            try:
                win = self.window()
                title = str(win.title()) if win is not None else ""
                return title == "Freeda" or title.startswith("Freeda Launcher")
            except Exception:  # noqa: BLE001
                return False

        sel = objc.selector(acceptsFirstMouse_, selector=b"acceptsFirstMouse:",
                            signature=objc._C_NSBOOL + b"@:@")
        objc.classAddMethods(host, [sel])
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[focus] first-click passthrough unavailable: {type(exc).__name__}: {exc}", flush=True)
        return False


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
            front = (new_mode == STACK_ALL or (new_mode == STACK_ORB and name == "orb")) \
                and name not in _minimized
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


def set_minimized(name: str, on: bool) -> None:
    """Mark a stackable widget minimized (or restored) so stacking leaves it alone."""
    if on:
        _minimized.add(name)
    else:
        _minimized.discard(name)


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

    def orb_click(self) -> str:
        return orb_click()

    def dismiss(self) -> bool:
        return dismiss()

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
_PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<script>
// Set by the host before the page loads (mini_orb.configure_face): the
// launcher's own Dock icon as a data URI, so the fan's Freeda marker and the
// Dock tile cannot drift apart (decision 0076). Empty means the marker falls
// back to its drawn glyph.
window.MINI_ROLE = "__MINI_ROLE__";
window.FREEDA_FACE = "__FREEDA_FACE__";
</script>
<style>
:root { --h: 214; --R: 28px; --orb: 131px; }
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; overflow: hidden;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
  user-select: none; -webkit-user-select: none;
}
#wrap { position: absolute; inset: 0; display: flex; align-items: flex-end; justify-content: flex-end; }

/* Launcher windows (decisions 0075, 0078): the orb window paints only the orb;
   the fan window paints only the app fan; the prompt-box window paints only the
   card and quick input. Keeping the orb out of every resizing window stops a
   resize carrying it to the window's top-left for a frame, and a separate box
   window means opening the box never moves the fan. */
body.orb-only #panel, body.orb-only #radial-track, body.orb-only #radial-apps,
body.orb-only #link { display: none; }
body.surface-only #orbbox, body.surface-only #name, body.surface-only #panel,
body.surface-only #link { display: none; }
body.panel-only #orbbox, body.panel-only #name, body.panel-only #radial-track,
body.panel-only #radial-apps, body.panel-only #link { display: none; }
/* The workspace Home card mounts the orb alone (role 'orbcard'): no fan, card,
   dock, name label or connector, with the orb sized to the frame and centred.
   The frame is transparent, so the Home card's own halo shows through. */
body.orb-card { --orb: 100%; }
body.orb-card #panel, body.orb-card #radial-track, body.orb-card #radial-apps,
body.orb-card #link, body.orb-card #name { display: none; }
body.orb-card #wrap { align-items: center; justify-content: center; }
/* The orb's halo fades at radius 2R, which lands outside a card-sized canvas,
   so the glow is cut off at the frame and reads as a hard square edge. Fade the
   canvas itself before that boundary so only the orb and its round glow show. */
body.orb-card #c {
  -webkit-mask-image: radial-gradient(circle at 50% 50%, #000 52%, transparent 86%);
  mask-image: radial-gradient(circle at 50% 50%, #000 52%, transparent 86%);
}
/* The box window is sized to the card alone, so it needs no clear space for the
   orb and fan (they are other windows). */
body.panel-only #panel { margin: 0 0 12px 0; }

/* Reasoning card + quick input (left of the globe) */
#panel {
  flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 8px;
  /* The 150px right gap keeps the card clear of the orb and the whole app fan,
     which live in the same window and can be on screen together.
     Keep it in step with MINI_PANEL_GAP in freeda.py. */
  margin: 0 150px 12px 4px;
  opacity: 0; transform: translateX(12px);
  pointer-events: none;
  transition: opacity .28s ease, transform .28s cubic-bezier(0.2, 0.8, 0.2, 1);
}
body.open #panel { opacity: 1; transform: translateX(0); pointer-events: auto; }
body.card-hidden #card { display: none; }
#card, #dock {
  border-radius: 18px;
  background: linear-gradient(180deg, rgba(14,24,64,.86), rgba(7,12,38,.90));
  border: 1px solid hsla(var(--h), 100%, 68%, .45);
  box-shadow: 0 0 22px hsla(var(--h), 100%, 60%, .22), inset 0 0 18px hsla(var(--h), 100%, 60%, .08);
  -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px);
  transition: border-color .5s, box-shadow .5s;
}
#card { padding: 10px 14px 11px 14px; }
#head { display: flex; align-items: center; gap: 9px; margin-bottom: 6px; }
#head svg { width: 17px; height: 17px; flex: none; fill: none; stroke: hsl(var(--h), 100%, 80%);
            stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; transition: stroke .5s; }
#title { font-size: 13.5px; font-weight: 500; color: #eef3ff; letter-spacing: .01em; }
#rt { flex: 1; min-width: 0; margin-left: 2px; font-size: 10px; letter-spacing: .03em; color: #8fa6cc;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
#mw { width: 74px; height: 20px; flex: none; }
#hide-card, #vis {
  flex: none; width: 22px; height: 22px; padding: 0; border-radius: 50%; cursor: pointer;
  color: #9fb3d4; background: rgba(255,255,255,.06); border: 1px solid rgba(170,195,235,.22);
  font: 15px/20px -apple-system, BlinkMacSystemFont, sans-serif;
}
#vis { font-size: 12px; line-height: 19px; }
#hide-card:hover, #vis:hover { color: #fff; background: rgba(255,255,255,.14); }
#log { margin: 0; padding: 0 0 0 4px; list-style: none; }
#log li {
  position: relative; padding-left: 13px; font-size: 11.5px; line-height: 1.55; color: #dbe8ff;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
#log li::before {
  content: ""; position: absolute; left: 2px; top: .68em; width: 3.5px; height: 3.5px;
  border-radius: 50%; background: hsl(var(--h), 100%, 78%);
}
#reply {
  display: none; font-size: 12px; line-height: 1.45; color: #e6efff; max-height: 66px;
  overflow-y: auto; padding-right: 4px; user-select: text; -webkit-user-select: text;
}
#reply.err { color: #fca5a5; }
#reply::-webkit-scrollbar { width: 4px; }
#reply::-webkit-scrollbar-thumb { background: rgba(140,180,255,.35); border-radius: 2px; }
body.has-reply #log { display: none; }
body.has-reply #reply { display: block; }

/* Decorative radial app fan. The native window grows around it so it never
   gets clipped; the orb remains the visual and interaction focal point. */
#radial-track, #radial-apps { position: absolute; inset: 0; pointer-events: none; }
/* Sized from JS and pinned to the same corner as the orb, so its coordinates
   do not depend on the window size. */
#radial-track { z-index: 1; left: auto; top: auto; right: 0; bottom: 0;
                overflow: visible; opacity: 0; transition: opacity .25s ease; }
#radial-track path { fill: none; stroke: hsla(var(--h), 100%, 78%, .26); stroke-width: 1;
                     stroke-dasharray: 2 6; }
#radial-apps { z-index: 2; }
/* Anchored to the window's bottom-right corner (where the orb sits) instead of
   its top-left, so the markers hold their place when the native window grows or
   shrinks around them. `--orb/2 - 32px` is the orb centre less one button box,
   which lands the -50% translate exactly on the orb centre. */
.radial-app {
  position: absolute; right: calc(var(--orb) / 2 - 32px); bottom: calc(var(--orb) / 2 - 32px);
  width: 32px; height: 32px; padding: 0;
  display: flex; align-items: center; justify-content: center; border-radius: 50%;
  color: var(--app-color); background: linear-gradient(160deg, rgba(17,30,68,.96), rgba(6,11,34,.97));
  border: 1px solid hsla(var(--h), 100%, 76%, .5);
  box-shadow: 0 0 13px var(--app-glow), inset 0 0 9px hsla(var(--h), 100%, 66%, .14);
  opacity: 0; pointer-events: none; cursor: pointer;
  transform: translate(-50%, -50%) scale(.18);
  transition: transform .48s cubic-bezier(.2,.85,.25,1.2), opacity .22s ease;
  transition-delay: calc(var(--stagger) * 32ms);
}
/* Placeholder markers (an entry with no `id`) take no clicks. */
.radial-app:disabled { cursor: not-allowed; }
.radial-app svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.7;
                  stroke-linecap: round; stroke-linejoin: round; }
/* The Freeda marker wears the launcher's Dock icon instead of a drawn glyph:
   the same face, cropped to the marker's circle. */
.radial-app-face { display: block; width: 100%; height: 100%; border-radius: 50%; object-fit: cover; }
.radial-app-label {
  position: absolute; left: 50%; top: calc(100% + 7px); transform: translate(-50%, -3px);
  padding: 3px 7px; border-radius: 8px; border: 1px solid rgba(150,190,245,.2);
  background: rgba(5,10,28,.94); color: #eaf2ff; font-size: 9px; line-height: 1.2;
  letter-spacing: .02em; white-space: nowrap; opacity: 0; transition: opacity .16s, transform .16s;
}
.radial-app:hover .radial-app-label { opacity: 1; transform: translate(-50%, 0); }
/* The markers nearest the window's right edge (the top of the arc) hang their
   label off their left side, so it cannot run past the edge. */
.radial-app-flip .radial-app-label { left: auto; right: 0; transform: translate(0, -3px); }
.radial-app-flip:hover .radial-app-label { transform: translate(0, 0); }
/* The Ask marker is set apart by its own ring and icon; its label, like every
   other marker's, stays hidden until the marker is hovered. */
.radial-app-ask { border-color: hsla(204, 100%, 78%, .9); }
/* The prompt box is never blanked while the fan is open: the panel and the fan
   share one window and are meant to be readable together. */
body.radial-open #radial-track { opacity: 1; }
body.radial-open .radial-app {
  opacity: 1; pointer-events: auto;
  transform: translate(calc(-50% + var(--dx)), calc(-50% + var(--dy))) scale(var(--app-scale, 1));
}
/* The scale lives inside `transform`, after the translate, so a grown marker
   still sits exactly on the arc. Once the fan has finished opening the stagger
   delay is dropped (a class the page sets), so hover and the front-marker step
   respond immediately. */
body.fan-settled .radial-app {
  transition: transform .18s ease, opacity .18s ease, border-color .16s ease, box-shadow .16s ease;
  transition-delay: 0s;
}
/* Closing retracts fast and in step with the window shrinking: the entrance
   stagger is dropped and one short uniform transition carries every marker
   back to the orb (a class the page sets while it collapses). */
body.fan-closing .radial-app {
  transition: transform .2s ease-in, opacity .16s ease-in;
  transition-delay: 0s;
}
body.radial-open .radial-app:hover {
  border-color: hsl(var(--h), 100%, 86%);
  box-shadow: 0 0 19px var(--app-glow), inset 0 0 12px hsla(var(--h), 100%, 72%, .24);
}
/* Every marker grows under the pointer, whatever its app is doing. */
body.radial-open .radial-app:hover { --app-scale: 1.13; }
/* The app in front gets an extra size step, so the fan shows which one the
   user is looking at; hovering it grows it a little more still. */
body.radial-open .radial-app.is-front { --app-scale: 1.19; }
body.radial-open .radial-app.is-front:hover { --app-scale: 1.3; }
/* An app that is already open lights its marker in the app's own colour. This
   comes after the hover rules on purpose: an open marker keeps its highlight
   while the pointer is over it. */
body.radial-open .radial-app.is-open {
  border-color: hsl(var(--h), 100%, 88%);
  background: linear-gradient(160deg, hsla(var(--h), 62%, 44%, .62), rgba(6, 11, 34, .95));
  box-shadow: 0 0 18px var(--app-glow), inset 0 0 11px hsla(var(--h), 100%, 74%, .3);
}
@media (prefers-reduced-motion: reduce) {
  .radial-app, #radial-track { transition-duration: .01ms; }
}

#dock { display: flex; align-items: center; gap: 9px; height: 42px; padding: 0 6px 0 13px; border-radius: 15px; }
#dock.busy { opacity: .62; }
#dock .cmd { width: 15px; height: 15px; flex: none; fill: none; stroke: hsl(var(--h), 100%, 82%);
             stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; transition: stroke .5s; }
#q {
  flex: 1; min-width: 0; background: transparent; border: none; outline: none;
  color: #eaf2ff; font-size: 12.5px; font-family: inherit; user-select: text; -webkit-user-select: text;
}
#q::placeholder { color: #8fa6cc; }
#send {
  flex: none; width: 28px; height: 28px; border-radius: 50%; padding: 0; cursor: pointer;
  background: hsla(var(--h), 90%, 55%, .22); border: 1px solid hsla(var(--h), 100%, 72%, .5);
  display: flex; align-items: center; justify-content: center; transition: all .18s;
}
#send:hover { background: hsla(var(--h), 90%, 60%, .38); }
#send svg { width: 14px; height: 14px; fill: none; stroke: #e6f0ff; stroke-width: 1.8;
            stroke-linecap: round; stroke-linejoin: round; }

/* Globe / face */
#orbbox { position: relative; z-index: 3; flex: none; width: var(--orb); height: var(--orb); }
#c { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
#name {
  position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
  font-size: calc(var(--R) * .38); font-weight: 500; letter-spacing: .01em;
  color: hsl(var(--h), 100%, 82%); text-shadow: 0 0 10px hsla(var(--h), 100%, 62%, .8);
  pointer-events: none; transition: color .5s;
}
/* In face mode the name sits under her, on the ripple base, instead of over her. */
body.face #name {
  top: auto; bottom: 2px; transform: translateX(-50%);
  font-size: 9.5px; letter-spacing: .14em; text-transform: uppercase; font-weight: 600;
}

/* Thin link from the card's corner to the globe */
#link { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none;
        opacity: 0; transition: opacity .18s; overflow: visible; }
body.open #link { opacity: 1; }
body.card-hidden #link { opacity: 0; }
#lp { fill: none; stroke-width: 1.2; stroke: hsla(var(--h), 100%, 76%, .6); }
#ld { fill: hsl(var(--h), 100%, 86%); filter: drop-shadow(0 0 4px hsl(var(--h), 100%, 70%)); }
</style></head>
<body>
<svg id="link"><path id="lp" d=""/><circle id="ld" r="3.2" cx="0" cy="0"/></svg>
<div id="wrap">
  <div id="panel">
    <div id="card">
      <div id="head">
        <svg viewBox="0 0 24 24"><path d="M9.5 3A2.5 2.5 0 0 0 7 5.5v.2A3 3 0 0 0 5 8.5a3 3 0 0 0 .8 2A3 3 0 0 0 5 13a3 3 0 0 0 1.6 2.6A2.8 2.8 0 0 0 9.5 19 2.5 2.5 0 0 0 12 16.5v-12A2.5 2.5 0 0 0 9.5 3z"/><path d="M14.5 3A2.5 2.5 0 0 1 17 5.5v.2a3 3 0 0 1 2 2.8 3 3 0 0 1-.8 2A3 3 0 0 1 19 13a3 3 0 0 1-1.6 2.6 2.8 2.8 0 0 1-2.9 3.4 2.5 2.5 0 0 1-2.5-2.5"/><path d="M9 9h1.5M13.5 12H15"/></svg>
        <span id="title">Reasoning…</span>
        <span id="rt"></span>
        <canvas id="mw"></canvas>
        <button id="vis" type="button" title="Switch look (orb / face)" aria-label="Switch look">&#9680;</button>
        <button id="hide-card" type="button" title="Hide reasoning" aria-label="Hide reasoning">×</button>
      </div>
      <ul id="log"></ul>
      <div id="reply"></div>
    </div>
    <div id="dock">
      <svg class="cmd" viewBox="0 0 24 24"><path d="M15 6v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3"/></svg>
      <input id="q" type="text" placeholder="Ask or send a command…" autocomplete="off" spellcheck="false">
      <button id="send" title="Send"><svg viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button>
    </div>
  </div>
  <svg id="radial-track" aria-hidden="true"><path id="radial-path" d=""/></svg>
  <div id="radial-apps" aria-label="Apps, actions coming soon"></div>
  <div id="orbbox"><canvas id="c"></canvas><div id="name">Freeda</div></div>
</div>
<script>
// The same page runs in up to two windows (decision 0075):
//   single  - one window holds the orb, the fan and the prompt box (default)
//   orb     - the fixed-size orb window
//   surface - the fan/prompt-box window that grows and shrinks
const ROLE = window.MINI_ROLE || 'single';
const IS_PANEL = ROLE === 'panel';
// The fan and the prompt box each have a window with no orb in it.
const IS_SURFACE = ROLE === 'surface' || IS_PANEL;
// The workspace Home card mounts the orb alone (role 'orbcard').
const IS_CARD = ROLE === 'orbcard';
const IS_SPLIT = ROLE !== 'single';
const WHO = IS_PANEL ? 'panel' : (ROLE === 'surface' ? 'surface' : 'orb');
document.body.classList.toggle('orb-only', ROLE === 'orb');
document.body.classList.toggle('orb-card', IS_CARD);
document.body.classList.toggle('surface-only', ROLE === 'surface');
document.body.classList.toggle('panel-only', IS_PANEL);
const $ = (id) => document.getElementById(id);
// The launcher's Dock icon, injected by the host; empty when the host has none.
// Matched by shape, not by a sentinel: the host replaces the placeholder
// everywhere in the template, so a literal comparison would end up comparing
// the icon with itself and always fall back to the glyph (decision 0076).
const FREEDA_FACE = /^data:image\//.test(window.FREEDA_FACE || '') ? window.FREEDA_FACE : '';
const TAU = Math.PI * 2;
const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
const hsla = (h, s, l, a) => 'hsla(' + h.toFixed(1) + ',' + s + '%,' + l + '%,' + clamp(a, 0, 1).toFixed(3) + ')';

// Ask, then the apps the launcher opens. Every entry here is live: the markers
// are evenly spaced around the same arc, whatever their count, and any entry
// without an `id` is a disabled placeholder (none right now).
const RADIAL_APPS = [
  { id: 'ask', name: 'Ask', hue: 204, glow: 'rgba(56,189,248,.38)', icon: '<path d="M20 11.5a7.5 7.5 0 0 1-8 7.5 8 8 0 0 1-3.5-.8L4 20l1.5-4A7.5 7.5 0 1 1 20 11.5Z"/><path d="M9.5 9a2.5 2.5 0 1 1 4.2 1.8c-.9.8-1.7 1-1.7 2.2M12 16.5h.01"/>' },
  { id: 'terminal', name: 'Terminal', hue: 160, glow: 'rgba(45,212,191,.32)',
    icon: '<path d="m5 6.5 5 5.5-5 5.5"/><path d="M13 18h6"/>' },
  { id: 'radio', name: 'Radio', hue: 28, glow: 'rgba(249,115,22,.34)',
    icon: '<circle cx="12" cy="12.6" r="2.3"/><path d="M8.7 9.3a4.7 4.7 0 0 0 0 6.6M15.3 9.3a4.7 4.7 0 0 1 0 6.6"/><path d="M5.8 6.4a8.8 8.8 0 0 0 0 12.4M18.2 6.4a8.8 8.8 0 0 1 0 12.4"/>' },
  { id: 'music', name: 'Music', hue: 218, glow: 'rgba(59,130,246,.34)',
    icon: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>' },
  { id: 'video', name: 'Video', hue: 268, glow: 'rgba(139,92,246,.34)',
    icon: '<rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="m10.5 9.4 4.8 2.6-4.8 2.6z"/>' },
  { id: 'movie', name: 'Movie', hue: 342, glow: 'rgba(244,63,94,.34)',
    icon: '<rect x="3" y="5" width="18" height="14" rx="2.6"/><path d="M8 5v14M16 5v14"/><path d="M3 9h5M3 15h5M16 9h5M16 15h5"/>' },
  { id: 'workspace', name: 'Workspace', hue: 194, glow: 'rgba(56,189,248,.32)',
    icon: '<rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="M3 9.4h18M9.6 9.4v10.1"/>' },
  { id: 'ide', name: 'IDE', hue: 250, glow: 'rgba(129,140,248,.34)',
    icon: '<path d="m9 8-4.5 4L9 16"/><path d="m15 8 4.5 4L15 16"/><path d="m13 6.5-2 11"/>' },
  { id: 'github', name: 'GitHub', hue: 138, glow: 'rgba(52,211,153,.32)',
    icon: '<circle cx="6.5" cy="6" r="2.4"/><circle cx="6.5" cy="18" r="2.4"/><circle cx="17.5" cy="9" r="2.4"/><path d="M6.5 8.4v7.2"/><path d="M17.5 11.4c0 3.2-3.4 4.1-6.6 4.4"/>' },
  // The big orb (decision 0076): it wears the launcher's own Dock icon, so the
  // fan, the Dock and the orb are one face. Clicking it raises the orb when it
  // is up and starts it when it is not, like every other marker.
  { id: 'orb', name: 'Freeda', hue: 214, glow: 'rgba(56,189,248,.42)', face: true }
];

// The orb sits in the window's bottom-right corner and the markers are anchored
// there in CSS, so the fan needs no window measurements at all: it holds its
// place while the native window grows or shrinks around it, and the radius
// scales with the orb.
// One marker, built once. The click wiring and the icon never change, so
// renderRadialApps keeps the element and only refreshes its position.
function radialButton(app) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'radial-app';
  button.setAttribute('aria-label', app.name);
  if (app.id) button.dataset.app = app.id;
  button.style.setProperty('--app-color', 'hsl(' + app.hue + ', 100%, 77%)');
  button.style.setProperty('--app-glow', app.glow);
  // A marker can carry the launcher's Dock icon (the Freeda face) instead of a
  // drawn glyph; without one it keeps a small orb, so the marker is never
  // blank (decision 0076).
  const face = app.face && FREEDA_FACE ? FREEDA_FACE : '';
  const glyph = face
    ? '<img class="radial-app-face" src="' + face + '" alt="">'
    : '<svg viewBox="0 0 24 24" aria-hidden="true">' +
      (app.icon || '<circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="2.2"/>') + '</svg>';
  button.innerHTML = glyph + '<span class="radial-app-label">' + app.name + '</span>';
  if (app.id === 'ask') {
    button.classList.add('radial-app-ask');
    button.addEventListener('click', (ev) => {
      ev.stopPropagation();
      // Ask flips the prompt box. On the single window the fan stays up; in the
      // split launcher the box takes the screen and the fan retracts first
      // (decision 0078).
      togglePrompt();
    });
  } else if (app.id) {
    button.addEventListener('click', (ev) => {
      ev.stopPropagation();
      // Each app marker opens its app, or raises it when it is already up;
      // the fan stays open so the rest are still in reach.
      runApp(app.id);
    });
  } else {
    button.disabled = true;
    button.title = app.name + ' — coming soon';
  }
  return button;
}

function renderRadialApps() {
  const root = $('radial-apps'), track = $('radial-track'), box = $('orbbox');
  if (!root || !box) return;
  const orb = box.offsetWidth || 131, half = orb / 2;
  const radius = orb * 2.05;                  // roomy gaps between the markers
  const fan = Math.ceil(radius * 2 + 80);   // square pinned bottom-right for the arc
  if (track) { track.style.width = fan + 'px'; track.style.height = fan + 'px'; }
  const corner = fan - half;                // orb centre in the track's coordinates
  // Arc runs -174° to -86°: near the full upper-left quadrant, spread wide so
  // the markers keep clear gaps across the whole app set (the fan gained the IDE
  // and GitHub, decision 0100). The inset from horizontal and vertical leaves
  // room for the markers and their labels.
  const step = 88 / (RADIAL_APPS.length - 1);
  const points = [[corner, corner]];
  // Reuse the markers when the set is unchanged. A resize lands right after the
  // fan opens (the native window grows around it), and rebuilding the buttons
  // there would snap them onto the arc and restart the entrance; only the
  // geometry is refreshed instead.
  const reuse = root.children.length === RADIAL_APPS.length;
  RADIAL_APPS.forEach((app, i) => {
    const angle = (-174 + i * step) * Math.PI / 180;
    const x = Math.cos(angle) * radius, y = Math.sin(angle) * radius;
    const button = reuse ? root.children[i] : radialButton(app);
    button.style.setProperty('--dx', x.toFixed(1) + 'px');
    button.style.setProperty('--dy', y.toFixed(1) + 'px');
    button.style.setProperty('--stagger', i);
    // Centred labels overhang the window's right edge for the markers at the
    // top of the arc, so those few hang theirs off their left side instead
    // (half the widest label, plus a little air).
    button.classList.toggle('radial-app-flip', half - x < 36);
    if (!reuse) root.appendChild(button);
    points.push([corner + x, corner + y]);
  });
  if (track) {
    const path = $('radial-path');
    path.setAttribute('d', points.map((p, i) => (i ? 'L ' : 'M ') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' '));
  }
  applyAppStates();
}
// Which apps are open, and which one is in front: the markers repaint from
// this whenever the fan is re-rendered, and a poll keeps it current.
let appStates = {};
function applyAppStates() {
  document.querySelectorAll('.radial-app').forEach((b) => {
    const st = (b.dataset.app && appStates[b.dataset.app]) || {};
    b.classList.toggle('is-open', !!st.open);
    b.classList.toggle('is-front', !!st.front);
  });
}
function setAppStates(states) { appStates = states || {}; applyAppStates(); }
let appPollTimer = null;
function pollAppStates() {
  if (!radialOn) return;
  const a = api();
  if (!a || !a.app_states) return;
  Promise.resolve(a.app_states())
    .then((s) => { if (radialOn) setAppStates(s); })
    .catch(() => {});
}
function startAppPolling() {
  stopAppPolling();
  pollAppStates();
  appPollTimer = setInterval(pollAppStates, 1200);
}
function stopAppPolling() {
  if (appPollTimer !== null) { clearInterval(appPollTimer); appPollTimer = null; }
}
let radialOn = false, fanSettleTimer = null, fanCloseTimer = null;
function setRadial(on) {
  radialOn = !!on;
  clearTimeout(fanSettleTimer);
  clearTimeout(fanCloseTimer);
  if (radialOn) {
    document.body.classList.remove('fan-closing');
    // Build the markers at their rest positions before the open class lands:
    // nodes inserted already-open do not animate, so the first open after
    // launch used to snap while later ones glided. Adding the class one frame
    // later gives every open the same entrance to run from.
    renderRadialApps();
    requestAnimationFrame(() => {
      if (!radialOn) return;
      document.body.classList.toggle('radial-open', true);
    });
    startAppPolling();
    // Drop the entrance stagger once the last marker has landed, so hover and
    // the front-marker step change straight away.
    fanSettleTimer = setTimeout(() => document.body.classList.add('fan-settled'),
                                RADIAL_APPS.length * 32 + 520);
  } else {
    // Retract fast and in step with the window shrinking: drop the entrance
    // stagger, mark the close, then take radial-open away on the next frame so
    // the short transition (not the entrance curve) carries every marker back.
    document.body.classList.remove('fan-settled');
    document.body.classList.add('fan-closing');
    requestAnimationFrame(() => document.body.classList.remove('radial-open'));
    fanCloseTimer = setTimeout(() => document.body.classList.remove('fan-closing'), 240);
    stopAppPolling();
    requestAnimationFrame(() => { if (!panelOn) renderRadialApps(); });
  }
}

const cv = $('c'), ctx = cv.getContext('2d');
let W = 0, H = 0, DPR = 1, CX = 0, CY = 0, R = 28;

function resize() {
  DPR = Math.min(2, window.devicePixelRatio || 1);
  W = cv.clientWidth || 131; H = cv.clientHeight || 131;
  // Assigning width/height clears the canvas, so only touch them when the
  // backing store really changed; otherwise every window resize blinks the orb.
  const bw = Math.max(1, Math.floor(W * DPR)), bh = Math.max(1, Math.floor(H * DPR));
  if (cv.width !== bw || cv.height !== bh) { cv.width = bw; cv.height = bh; }
  CX = W / 2; CY = H / 2;
  R = Math.min(W, H) / 3;
  document.documentElement.style.setProperty('--R', R.toFixed(1) + 'px');
}

// Debounced resize to prevent jitter when the native window expands
let resizeTimer;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    resize();
    drawLink();
    if (radialOn) renderRadialApps();
  }, 150);
});

resize();

// Shared by both looks. hue/amp/spin/arc/web/glow/rim/shrink/twist drive the orb;
// the face reuses them and adds wave (energy strength), ws (wave speed) and spark (neural firing).
const STATES = {
  idle:      { hue: 214, amp: 0.10, spin: 0.16, arc: 0.35, web: 0.55, glow: 0.75, rim: 0.80, shrink: 0.00, twist: 0, wave: 0.30, ws: 110, spark: 0.00 },
  listening: { hue: 192, amp: 0.18, spin: 0.28, arc: 0.60, web: 0.70, glow: 0.90, rim: 1.00, shrink: 0.04, twist: 0, wave: 0.60, ws: 230, spark: 0.00 },
  thinking:  { hue: 268, amp: 0.30, spin: 1.00, arc: 1.60, web: 1.00, glow: 1.00, rim: 0.95, shrink: 0.02, twist: 1, wave: 0.85, ws: 380, spark: 0.55 },
  speaking:  { hue: 200, amp: 0.20, spin: 0.42, arc: 0.80, web: 0.85, glow: 1.00, rim: 1.00, shrink: 0.00, twist: 0, wave: 0.70, ws: 300, spark: 0.00 },
};
const cur = Object.assign({}, STATES.idle);
let target = 'idle';
let visual = 'orb';
// The surface window has no orb to drive the card's colour, so it smooths the
// state hue itself with the same time constant; both windows stay in step.
let curHue = 214;

// Particle constellation, ported from the workspace left panel's drawDots: a
// spherical shell of points joined by proximity lines, replacing the globe's
// old surface sparkles. Kept as {x,y,z} so it rides the globe's rotation.
const N_P = 140;
const pts = [];
for (let i = 0; i < N_P; i++) {
  const u = Math.random() * 2 - 1, th = Math.random() * TAU;
  const r = Math.cbrt(Math.random()) * 0.9 + 0.1, s = Math.sqrt(1 - u * u);
  pts.push({ x: Math.cos(th) * s * r, y: u * r, z: Math.sin(th) * s * r });
}
const SEG = 56;
const COS = new Float32Array(SEG + 1), SIN = new Float32Array(SEG + 1);
for (let i = 0; i <= SEG; i++) { COS[i] = Math.cos(i / SEG * TAU); SIN[i] = Math.sin(i / SEG * TAU); }
const ARCS = [];
for (let k = 0; k < 14; k++) {
  ARCS.push({ tx: Math.random() * Math.PI, tz: Math.random() * Math.PI, ry: Math.random() * TAU,
              sp: (Math.random() < 0.5 ? -1 : 1) * (0.3 + Math.random() * 0.9),
              rad: 0.9 + Math.random() * 0.09 });
}
const bx = new Float32Array(SEG + 2), by = new Float32Array(SEG + 2), bz = new Float32Array(SEG + 2);

const spriteCache = new Map();
function getSprite(h) {
  const key = Math.round(h / 2);
  let c = spriteCache.get(key);
  if (c) return c;
  c = document.createElement('canvas');
  c.width = c.height = 40;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(20, 20, 0, 20, 20, 20);
  grad.addColorStop(0.00, 'hsla(' + (key * 2) + ',70%,94%,1)');
  grad.addColorStop(0.22, 'hsla(' + (key * 2) + ',95%,68%,0.95)');
  grad.addColorStop(0.50, 'hsla(' + (key * 2) + ',95%,56%,0.22)');
  grad.addColorStop(1.00, 'hsla(' + (key * 2) + ',95%,50%,0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 40, 40);
  spriteCache.set(key, c);
  return c;
}

let voice = 0, voiceTarget = 0, nextBurst = 0, kick = 0, hover = 0, hoverT = 0;
let gazeTX = 0, gazeTY = 0;
function updateVoice(t, dt, mode) {
  if (mode === 'speaking' || mode === 'listening') {
    if (t > nextBurst) {
      const peak = mode === 'speaking' ? 1.0 : 0.6;
      voiceTarget = Math.random() < 0.18 ? 0.05 : (0.3 + Math.random() * 0.7) * peak;
      nextBurst = t + (mode === 'speaking' ? 0.07 : 0.12) + Math.random() * 0.2;
    }
    voice += (voiceTarget - voice) * (1 - Math.exp(-dt * 14));
  } else {
    voice += (0 - voice) * (1 - Math.exp(-dt * 6));
  }
}

function strokeSide(xs, ys, zs, n, front) {
  ctx.beginPath();
  let pen = false;
  for (let i = 0; i < n - 1; i++) {
    const on = ((zs[i] + zs[i + 1]) * 0.5 > 0) === front;
    if (on) {
      if (!pen) { ctx.moveTo(xs[i], ys[i]); pen = true; }
      ctx.lineTo(xs[i + 1], ys[i + 1]);
    } else { pen = false; }
  }
  ctx.stroke();
}

function drawSphere(t, rot, Rr, h, energy, sprite) {
  const scale = Rr / 70;
  let g = ctx.createRadialGradient(CX, CY, 0, CX, CY, Rr);
  g.addColorStop(0.00, 'rgba(4,10,28,0.66)');
  g.addColorStop(0.62, 'rgba(6,16,44,0.55)');
  g.addColorStop(0.88, hsla(h, 100, 42, 0.30));
  g.addColorStop(1.00, hsla(h, 100, 58, 0.50));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(CX, CY, Rr, 0, TAU); ctx.fill();
  ctx.globalCompositeOperation = 'lighter';
  ctx.save();
  ctx.beginPath(); ctx.arc(CX, CY, Rr * 0.99, 0, TAU); ctx.clip();
  const blobs = [
    [CX + Rr * 0.38 * Math.cos(t * 0.30), CY - Rr * 0.32 * Math.sin(t * 0.26), 0.75, h + 55, 0.17],
    [CX - Rr * 0.40 * Math.cos(t * 0.22 + 1), CY + Rr * 0.30 * Math.sin(t * 0.31), 0.70, h, 0.15],
    [CX + Rr * 0.10 * Math.sin(t * 0.4), CY + Rr * 0.45, 0.55, h - 12, 0.10],
  ];
  for (const b of blobs) {
    g = ctx.createRadialGradient(b[0], b[1], 0, b[0], b[1], Rr * b[2]);
    g.addColorStop(0, hsla(b[3], 95, 60, b[4] * cur.glow + voice * 0.05));
    g.addColorStop(1, hsla(b[3], 95, 55, 0));
    ctx.fillStyle = g; ctx.fillRect(CX - Rr, CY - Rr, Rr * 2, Rr * 2);
  }
  ctx.restore();
  const tilt = 0.30 + 0.10 * Math.sin(t * 0.37), cosT = Math.cos(tilt), sinT = Math.sin(tilt);
  ctx.lineCap = 'round';
  for (let k = 0; k < ARCS.length; k++) {
    const a = ARCS[k];
    const ryk = a.ry + rot * a.sp * (0.5 + cur.arc);
    const cxk = Math.cos(a.tx), sxk = Math.sin(a.tx), czk = Math.cos(a.tz), szk = Math.sin(a.tz);
    const cyk = Math.cos(ryk), syk = Math.sin(ryk);
    for (let i = 0; i <= SEG; i++) {
      const x = COS[i], y = SIN[i];
      const y1 = y * cxk, z1 = y * sxk;
      const x2 = x * czk - y1 * szk, y2 = x * szk + y1 * czk;
      const d = a.rad * (1 + energy * 0.05 * Math.sin(i * 0.35 + t * 1.3 + k));
      const X = (x2 * cyk + z1 * syk) * d, Z = (-x2 * syk + z1 * cyk) * d, Y = y2 * d;
      const Y3 = Y * cosT - Z * sinT, Z3 = Y * sinT + Z * cosT;
      const persp = 1 / (1 - Z3 * 0.16);
      bx[i] = CX + X * Rr * persp; by[i] = CY + Y3 * Rr * persp; bz[i] = Z3;
    }
    const hh = k % 3 === 0 ? h + 50 : h;
    ctx.lineWidth = 0.7;
    ctx.strokeStyle = hsla(hh, 95, 70, 0.14 * cur.web);
    strokeSide(bx, by, bz, SEG + 1, false);
    ctx.strokeStyle = hsla(hh, 100, 76, 0.40 * cur.web);
    strokeSide(bx, by, bz, SEG + 1, true);
  }
  // Particle constellation (workspace drawDots): a shell of points joined by
  // proximity lines, replacing the old surface sparkles. The glass body, the
  // arcs and the rim are untouched.
  const cosA = Math.cos(cloudRot), sinA = Math.sin(cloudRot);
  const dct = Math.cos(0.3), dsn = Math.sin(0.3), pk = [];
  for (let i = 0; i < N_P; i++) {
    const p = pts[i];
    const x = p.x * cosA + p.z * sinA, z = -p.x * sinA + p.z * cosA;
    const y = p.y * dct - z * dsn, z2 = p.y * dsn + z * dct;
    const grow = 1 + energy * 0.07 * Math.sin(p.y * 9 - t * 11);
    pk.push([CX + x * Rr * grow, CY + y * Rr * grow, (z2 + 1) / 2]);
  }
  ctx.globalCompositeOperation = 'lighter';
  const halo = ctx.createRadialGradient(CX, CY, Rr * 0.4, CX, CY, Rr * 2);
  halo.addColorStop(0, hsla(h, 100, 55, 0.12 + cur.glow * 0.20));
  halo.addColorStop(1, hsla(h, 100, 50, 0));
  ctx.fillStyle = halo; ctx.fillRect(CX - Rr * 2, CY - Rr * 2, Rr * 4, Rr * 4);
  const lim = Rr * 0.42;
  ctx.lineWidth = 0.8 * scale;
  for (let i = 0; i < pk.length; i++) {
    for (let j = i + 1; j < pk.length; j++) {
      const dx = pk[i][0] - pk[j][0], dy = pk[i][1] - pk[j][1], d = Math.hypot(dx, dy);
      if (d < lim) {
        ctx.strokeStyle = hsla(h, 100, 70, (1 - d / lim) * 0.4 * (0.3 + (pk[i][2] + pk[j][2]) / 2));
        ctx.beginPath(); ctx.moveTo(pk[i][0], pk[i][1]); ctx.lineTo(pk[j][0], pk[j][1]); ctx.stroke();
      }
    }
  }
  for (let i = 0; i < pk.length; i++) {
    const q = pk[i];
    ctx.fillStyle = hsla(h, 100, 78, 0.2 + 0.8 * q[2]);
    ctx.beginPath(); ctx.arc(q[0], q[1], (0.6 + 1.7 * q[2]) * scale, 0, TAU); ctx.fill();
  }
  ctx.globalAlpha = 1;
  ctx.globalAlpha = 1;
  const pulse = (0.88 + 0.12 * Math.sin(t * 2.0) + voice * 0.3) * cur.rim;
  g = ctx.createRadialGradient(CX, CY, Rr * 0.96, CX, CY, Rr * 1.38);
  g.addColorStop(0, hsla(h, 100, 60, 0.30 * pulse));
  g.addColorStop(1, hsla(h, 100, 55, 0));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(CX, CY, Rr * 1.38, 0, TAU); ctx.fill();
  const passes = [[8, 0.07], [4.5, 0.15], [2.4, 0.34]];
  for (const ps of passes) {
    ctx.lineWidth = ps[0];
    ctx.strokeStyle = hsla(h, 100, 58, ps[1] * pulse);
    ctx.beginPath(); ctx.arc(CX, CY, Rr, 0, TAU); ctx.stroke();
  }
  g = ctx.createLinearGradient(CX - Rr, CY - Rr, CX + Rr, CY + Rr);
  g.addColorStop(0.00, hsla(h - 8, 100, 90, 1));
  g.addColorStop(0.35, hsla(h, 100, 70, 0.95));
  g.addColorStop(0.62, hsla(h + 48, 100, 68, 0.9));
  g.addColorStop(1.00, hsla(h, 100, 62, 0.85));
  ctx.lineWidth = 1.6;
  ctx.globalAlpha = clamp(0.7 + 0.3 * pulse, 0, 1);
  ctx.strokeStyle = g;
  ctx.beginPath(); ctx.arc(CX, CY, Rr, 0, TAU); ctx.stroke();
  ctx.globalAlpha = 1;
}

// ---------------------------------------------------------------------------
// Face: Freeda's face as a living node network.
// Everything is designed in "art space" (1108 x 960, taken from the reference
// image) and mapped to the canvas each frame with a little parallax, so the
// head sways, the eyes follow the pointer and the afro drifts behind her face.
// Same vocabulary as the orb: glowing sprite nodes, additive web, hue per state.
// ---------------------------------------------------------------------------
function mulberry32(a) {
  return function () {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

const Face = (function () {
  const IW = 1108, IH = 960, AX = 528, HEAD = [535, 400];
  const rnd = mulberry32(20261021);
  const HAIR = { cx: 527, cy: 337, rx: 330, ry: 272 };
  const FG = { cx: 530, cy: 486, rx: 128, ry: 176 };
  const DISC = { cx: 525, cy: 853, rx: 355, ry: 58 };
  const WAVE_P = 330, WAVE_W = 70;
  const ORIGINS = {
    idle: [[525, 855]],
    listening: [[400, 505], [656, 505]],
    thinking: [[530, 330]],
    speaking: [[530, 612]],
  };

  const hairBump = (a) => 1 + 0.030 * Math.sin(a * 13 + 1.3) + 0.022 * Math.sin(a * 27 + 0.4) + 0.014 * Math.sin(a * 47 + 2.1);
  const faceW = (ty) => FG.rx * Math.sqrt(Math.max(0, 1 - ty * ty)) * (1 - 0.26 * Math.pow(Math.max(0, ty), 1.5));
  function insideFace(x, y, d) {
    const ty = (y - FG.cy) / FG.ry;
    if (Math.abs(ty) > 1 + d / FG.ry) return false;
    return Math.abs(x - FG.cx) <= faceW(clamp(ty, -1, 1)) + d;
  }
  function insideHair(x, y, m) {
    const dx = (x - HAIR.cx) / HAIR.rx, dy = (y - HAIR.cy) / HAIR.ry;
    return Math.hypot(dx, dy) < hairBump(Math.atan2(dy, dx)) - m / HAIR.rx;
  }
  function pip(poly, x, y) {
    let c = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
      if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi)) c = !c;
    }
    return c;
  }

  // neck + shoulders, ending on the ripple base
  const SHOULDER = [[448, 650], [440, 700], [436, 735], [410, 768], [330, 800], [240, 818]];
  const BODY = SHOULDER.slice();
  for (let x = 240; x <= 816; x += 48) {
    BODY.push([x, DISC.cy - DISC.ry * Math.sqrt(Math.max(0, 1 - Math.pow((x - 525) / 355, 2)))]);
  }
  for (let i = SHOULDER.length - 1; i >= 0; i--) BODY.push([2 * AX - SHOULDER[i][0], SHOULDER[i][1]]);

  const HAIR_OUT = [];
  for (let i = 0; i < 120; i++) {
    const a = TAU * i / 120, r = hairBump(a);
    HAIR_OUT.push([HAIR.cx + HAIR.rx * r * Math.cos(a), HAIR.cy + HAIR.ry * r * Math.sin(a)]);
  }
  const FACE_OUT = [];
  for (let k = 0; k < 64; k++) {
    const ph = TAU * k / 64, ty = -Math.cos(ph), side = Math.sin(ph) >= 0 ? 1 : -1;
    FACE_OUT.push([FG.cx + side * faceW(ty), FG.cy + FG.ry * ty]);
  }

  // Poisson-disc scatter inside a region (grid accelerated)
  function scatter(inside, b, minD, attempts) {
    const cell = minD / Math.SQRT2, gw = Math.ceil(IW / cell) + 1, gh = Math.ceil(IH / cell) + 1;
    const grid = new Int32Array(gw * gh).fill(-1), out = [];
    const ok = (x, y) => {
      const gx = Math.floor(x / cell), gy = Math.floor(y / cell);
      for (let j = Math.max(0, gy - 2); j <= Math.min(gh - 1, gy + 2); j++) {
        for (let i = Math.max(0, gx - 2); i <= Math.min(gw - 1, gx + 2); i++) {
          const k = grid[j * gw + i];
          if (k >= 0) { const p = out[k]; if ((p[0] - x) * (p[0] - x) + (p[1] - y) * (p[1] - y) < minD * minD) return false; }
        }
      }
      return true;
    };
    for (let n = 0; n < attempts; n++) {
      const x = b[0] + rnd() * (b[2] - b[0]), y = b[1] + rnd() * (b[3] - b[1]);
      if (inside(x, y) && ok(x, y)) { grid[Math.floor(y / cell) * gw + Math.floor(x / cell)] = out.length; out.push([x, y]); }
    }
    return out;
  }

  // ---- the node network: region 0 afro, 1 face, 2 neck + shoulders
  const NODES = [];
  function addNode(x, y, z, reg) {
    const n = { x, y, z, reg, ph: rnd() * TAU, sp: 0.8 + rnd() * 1.4, s: 0.5 + rnd() * 0.8,
                e: 0, f: 0, pending: false, wake: 0, hop: 0, nb: [], sx: 0, sy: 0 };
    NODES.push(n);
    return n;
  }
  scatter((x, y) => insideHair(x, y, 10) && !insideFace(x, y, 16), [190, 60, 870, 625], 30, 9000)
    .forEach((p) => addNode(p[0], p[1], -0.15 - 0.5 * rnd(), 0));
  const contourStart = NODES.length;
  FACE_OUT.forEach((p) => addNode(p[0], p[1], 0.55, 1));
  scatter((x, y) => insideFace(x, y, -14), [FG.cx - FG.rx, FG.cy - FG.ry, FG.cx + FG.rx, FG.cy + FG.ry], 26, 4000)
    .forEach((p) => {
      const u = (p[0] - FG.cx) / FG.rx;
      addNode(p[0], p[1], 0.55 + 0.4 * (1 - u * u), 1);
    });
  scatter((x, y) => pip(BODY, x, y), [170, 640, 890, 860], 34, 6000)
    .forEach((p) => addNode(p[0], p[1], 0.15, 2));

  const edgeSet = new Set(), EDGES = [];
  function addEdge(i, j) {
    const key = i < j ? i * 4096 + j : j * 4096 + i;
    if (i === j || edgeSet.has(key)) return;
    edgeSet.add(key); EDGES.push(i < j ? [i, j] : [j, i]);
  }
  const KN = [4, 3, 4], MAXD = [58, 52, 68];
  for (let i = 0; i < NODES.length; i++) {
    const a = NODES[i], cand = [];
    for (let j = 0; j < NODES.length; j++) {
      const b = NODES[j];
      if (j === i || b.reg !== a.reg) continue;
      const dx = a.x - b.x, dy = a.y - b.y, d = dx * dx + dy * dy;
      if (d < MAXD[a.reg] * MAXD[a.reg]) cand.push([d, j]);
    }
    cand.sort((p, q) => p[0] - q[0]);
    for (let k = 0; k < Math.min(KN[a.reg], cand.length); k++) addEdge(i, cand[k][1]);
  }
  for (let k = 0; k < FACE_OUT.length; k++) addEdge(contourStart + k, contourStart + (k + 1) % FACE_OUT.length);
  const EA = new Int32Array(EDGES.length), EB = new Int32Array(EDGES.length);
  EDGES.forEach((e, i) => {
    EA[i] = e[0]; EB[i] = e[1];
    NODES[e[0]].nb.push(NODES[e[1]]); NODES[e[1]].nb.push(NODES[e[0]]);
  });
  const LV = [[], [], [], [], [], []];

  // orbit arcs around the head (3D rings, drawn behind and in front of her)
  const ORBITS = [
    { R: 455, roll: -0.42, pitch: 0.30, a0: 0.4, sp: 0.55, len: 2.3, hue: 0 },
    { R: 420, roll: 0.34, pitch: 0.36, a0: 2.6, sp: -0.42, len: 2.0, hue: 30 },
    { R: 385, roll: -0.12, pitch: 0.52, a0: 4.4, sp: 0.33, len: 1.7, hue: -20 },
  ];
  const ORBIT_M = 42;

  // ---- per-frame projection state
  let sc = 0.1, OX = 0, OY = 0, yawS = 0, pitchS = 0, breS = 1, mx = 0, my = 0;
  let gx = 0, gy = 0, lastT = 0, blinkStart = -10, nextBlink = 2.2, pxs = 1;
  function M(x, y, z) {
    const xx = AX + (x + z * yawS * 95 - AX) * breS;
    const yy = 480 + (y + z * pitchS * 70 - 480) * breS;
    mx = OX + xx * sc; my = OY + yy * sc;
  }
  function trace(pts, z, close) {
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      M(pts[i][0], pts[i][1], z);
      if (i) ctx.lineTo(mx, my); else ctx.moveTo(mx, my);
    }
    if (close) ctx.closePath();
  }
  function glowStroke(h, pulse, k) {
    const passes = [[7, 0.07], [3.8, 0.15], [1.8, 0.42]];
    for (const ps of passes) {
      ctx.lineWidth = ps[0] * pxs * (k || 1);
      ctx.strokeStyle = hsla(h, 100, 60, ps[1] * pulse);
      ctx.stroke();
    }
  }
  function ellipseGlow(cx, cy, rx, ry, color0, color1, mid) {
    ctx.save(); ctx.translate(cx, cy); ctx.scale(1, ry / rx);
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, rx);
    g.addColorStop(0, color0); if (mid) g.addColorStop(mid[0], mid[1]); g.addColorStop(1, color1);
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, rx, 0, TAU); ctx.fill();
    ctx.restore();
  }

  function drawDisc(t, h, pulse) {
    M(DISC.cx, DISC.cy, 0.1);
    const cx = mx, cy = my, rx = DISC.rx * sc, ry = DISC.ry * sc;
    ctx.globalCompositeOperation = 'source-over';
    ellipseGlow(cx, cy, rx, ry, hsla(h, 100, 45, 0.55), hsla(h, 100, 50, 0.38),
                [0.5, 'rgba(5,13,42,0.64)']);
    ctx.globalCompositeOperation = 'lighter';
    const p = (t * (1.1 + cur.arc * 0.9)) % 11;
    for (let i = 0; i < 9; i++) {
      const f = Math.pow((i + 1) / 9, 1.25), I = Math.exp(-Math.pow(p - i * 1.1, 2) * 0.7);
      ctx.lineWidth = (0.6 + 0.9 * I) * pxs;
      ctx.strokeStyle = hsla(h, 100, 66 + 14 * I, (0.15 + 0.55 * I + voice * 0.15) * cur.rim);
      ctx.beginPath(); ctx.ellipse(cx, cy, rx * f, ry * f, 0, 0, TAU); ctx.stroke();
    }
    ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, 0, TAU);
    glowStroke(h, pulse, 0.8);
    const g = ctx.createLinearGradient(cx, cy, cx, cy - 92 * sc);
    g.addColorStop(0, hsla(h, 100, 82, 0.75)); g.addColorStop(1, hsla(h, 100, 70, 0));
    ctx.strokeStyle = g; ctx.lineWidth = 1.3 * pxs;
    ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx, cy - 92 * sc); ctx.stroke();
    const s = 18 * pxs;
    ctx.globalAlpha = clamp(0.7 + 0.3 * pulse, 0, 1);
    ctx.drawImage(getSprite(h), cx - s / 2, cy - s / 2, s, s);
    ctx.globalAlpha = 1;
  }

  function drawOrbits(t, h, front) {
    ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round';
    const arcGain = 0.55 + 0.45 * Math.min(1.4, cur.arc);
    for (let k = 0; k < ORBITS.length; k++) {
      const A = ORBITS[k], cr = Math.cos(A.roll), sr = Math.sin(A.roll), cp = Math.cos(A.pitch), sp = Math.sin(A.pitch);
      const head = A.a0 + t * A.sp * (0.35 + cur.arc * 0.9), dir = A.sp > 0 ? 1 : -1, hh = h + A.hue;
      let px = 0, py = 0, pz = 0;
      for (let i = 0; i <= ORBIT_M; i++) {
        const a = head - dir * i * (A.len / ORBIT_M);
        const x0 = A.R * Math.cos(a), z0 = A.R * Math.sin(a);
        const x1 = x0 * cr, y1 = x0 * sr, y2 = y1 * cp - z0 * sp, z2 = y1 * sp + z0 * cp;
        const persp = 1 / (1 - z2 / (A.R * 5));
        M(HEAD[0] + x1 * persp, HEAD[1] + y2 * persp, 0);
        if (i > 0 && ((z2 + pz) * 0.5 > 0) === front) {
          const u = 1 - i / ORBIT_M;
          ctx.lineWidth = (0.5 + 1.5 * u) * pxs;
          ctx.strokeStyle = hsla(hh, 100, 62 + 22 * u, (0.04 + 0.62 * u * u) * arcGain * (front ? 1 : 0.55));
          ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(mx, my); ctx.stroke();
        }
        if (i === 0 && (z2 > 0) === front) {
          const s = 8 * pxs;
          ctx.globalAlpha = front ? 0.95 : 0.45;
          ctx.drawImage(getSprite(hh), mx - s / 2, my - s / 2, s, s);
          ctx.globalAlpha = 1;
        }
        px = mx; py = my; pz = z2;
      }
    }
  }

  function updateNodes(t, dt) {
    const O = ORIGINS[curState] || ORIGINS.idle;
    const strength = cur.wave * (curState === 'speaking' ? 0.5 + voice * 1.1 : 1);
    const jit = 1.2 + cur.amp * 8, tw = cur.twist * Math.sin(t * 0.8) * 0.05;
    if (cur.spark > 0.02 && Math.random() < cur.spark * dt * 12) {
      const n = NODES[(Math.random() * NODES.length) | 0];
      if (n.reg < 2 && !n.pending) { n.pending = true; n.wake = t; n.hop = 5; }
    }
    const decay = Math.exp(-dt * 3);
    for (let i = 0; i < NODES.length; i++) {
      const n = NODES[i];
      let x = n.x, y = n.y;
      if (n.reg === 0 && tw) {
        const dx = x - HAIR.cx, dy = y - HAIR.cy, a = tw * (1 - Math.hypot(dx / HAIR.rx, dy / HAIR.ry) * 0.5);
        const c = Math.cos(a), s = Math.sin(a);
        x = HAIR.cx + dx * c - dy * s; y = HAIR.cy + dx * s + dy * c;
      }
      const j = n.reg === 0 ? 1 : 0.4;
      x += Math.sin(t * 1.3 + n.ph) * jit * j; y += Math.cos(t * 1.1 + n.ph * 1.7) * jit * j;
      M(x, y, n.z); n.sx = mx; n.sy = my;

      let d = 1e9;
      for (let k = 0; k < O.length; k++) d = Math.min(d, Math.hypot(n.x - O[k][0], n.y - O[k][1]));
      const dd = ((d - t * cur.ws) % WAVE_P + WAVE_P) % WAVE_P, m = Math.min(dd, WAVE_P - dd);
      const wv = Math.exp(-(m * m) / (WAVE_W * WAVE_W)) * (1 - Math.min(0.6, d / 1100)) * strength;

      if (n.pending && t >= n.wake) {
        n.pending = false; n.f = 1;
        if (n.hop > 0) for (const b of n.nb) if (b.f < 0.25 && !b.pending) { b.pending = true; b.wake = t + 0.05 + Math.random() * 0.06; b.hop = n.hop - 1; }
      }
      n.f *= decay;
      const twk = 0.5 + 0.5 * Math.sin(t * n.sp + n.ph);
      n.e = clamp(0.16 + twk * 0.34 * cur.glow + wv * 0.75 + n.f, 0, 1.3) + voice * 0.08;
    }
  }

  function drawFills(t, h) {
    ctx.globalCompositeOperation = 'source-over';
    // neck + shoulders
    trace(BODY, 0.15, true);
    ctx.fillStyle = 'rgba(5,12,40,0.62)'; ctx.fill();
    ctx.globalCompositeOperation = 'lighter';
    M(AX, 650, 0.15); const g0 = ctx.createLinearGradient(0, my, 0, OY + 850 * sc);
    g0.addColorStop(0, hsla(h, 100, 50, 0.20 * cur.glow)); g0.addColorStop(1, hsla(h, 100, 45, 0.04));
    ctx.fillStyle = g0; ctx.fill();
    // afro
    ctx.globalCompositeOperation = 'source-over';
    trace(HAIR_OUT, -0.3, true);
    M(HAIR.cx, HAIR.cy, -0.3);
    let g = ctx.createRadialGradient(mx, my, 0, mx, my, HAIR.rx * sc);
    g.addColorStop(0.00, 'rgba(5,12,38,0.58)'); g.addColorStop(0.70, 'rgba(6,16,50,0.60)');
    g.addColorStop(0.93, hsla(h, 100, 40, 0.28)); g.addColorStop(1.00, hsla(h, 100, 56, 0.50));
    ctx.fillStyle = g; ctx.fill();
    ctx.save(); ctx.clip();
    ctx.globalCompositeOperation = 'lighter';
    const Rr = HAIR.rx * sc, blobs = [
      [mx + Rr * 0.45 * Math.cos(t * 0.30), my - Rr * 0.30 * Math.sin(t * 0.26), 0.75, h + 55, 0.17],
      [mx - Rr * 0.48 * Math.cos(t * 0.22 + 1), my + Rr * 0.22 * Math.sin(t * 0.31), 0.70, h, 0.15],
      [mx + Rr * 0.10 * Math.sin(t * 0.4), my + Rr * 0.40, 0.55, h - 12, 0.10],
    ];
    for (const b of blobs) {
      g = ctx.createRadialGradient(b[0], b[1], 0, b[0], b[1], Rr * b[2]);
      g.addColorStop(0, hsla(b[3], 95, 60, b[4] * cur.glow + voice * 0.05));
      g.addColorStop(1, hsla(b[3], 95, 55, 0));
      ctx.fillStyle = g; ctx.fillRect(mx - Rr * 1.2, my - Rr * 1.2, Rr * 2.4, Rr * 2.4);
    }
    ctx.restore();
    // face
    ctx.globalCompositeOperation = 'source-over';
    trace(FACE_OUT, 0.55, true);
    M(FG.cx, FG.cy - 30, 0.55);
    g = ctx.createRadialGradient(mx, my, 0, mx, my, FG.ry * sc);
    g.addColorStop(0, hsla(h, 80, 24, 0.50)); g.addColorStop(0.6, 'rgba(8,20,60,0.56)');
    g.addColorStop(1, hsla(h, 100, 40, 0.30));
    ctx.fillStyle = g; ctx.fill();
  }

  function drawMesh(h) {
    for (let i = 0; i < EA.length; i++) {
      const e = (NODES[EA[i]].e + NODES[EB[i]].e) * 0.5;
      let L = (e * 5.2) | 0; if (L > 5) L = 5;
      LV[L].push(i);
    }
    ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round';
    const lw = Math.max(0.55, sc * 6);
    for (let L = 0; L < 6; L++) {
      const list = LV[L];
      if (!list.length) continue;
      ctx.beginPath();
      for (let k = 0; k < list.length; k++) {
        const a = NODES[EA[list[k]]], b = NODES[EB[list[k]]];
        ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
      }
      ctx.lineWidth = lw * (0.7 + L * 0.16);
      ctx.strokeStyle = hsla(h + (L > 3 ? 24 : 0), 100, 58 + L * 6, (0.05 + 0.11 * L) * cur.web);
      ctx.stroke();
      list.length = 0;
    }
    const sprite = getSprite(h);
    for (let i = 0; i < NODES.length; i++) {
      const n = NODES[i], e = clamp(n.e, 0, 1.3), depth = (n.z + 1) / 2;
      ctx.globalAlpha = clamp((0.22 + 0.78 * Math.min(1, e)) * (0.55 + 0.45 * depth) * (0.65 + 0.35 * cur.glow), 0, 1);
      const sz = (3.0 + n.s * 3.2) * (0.6 + 0.7 * e) * pxs;
      ctx.drawImage(sprite, n.sx - sz / 2, n.sy - sz / 2, sz, sz);
    }
    ctx.globalAlpha = 1;
  }

  function drawOutlines(t, h, pulse) {
    ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    // afro rim
    trace(HAIR_OUT, -0.3, true);
    ctx.lineWidth = 1.2 * pxs; ctx.strokeStyle = hsla(h, 100, 70, 0.30 * pulse); ctx.stroke();
    // neck + shoulders
    for (const s of [-1, 1]) {
      const P = (dx, y) => { M(AX + s * dx, y, 0.15); return [mx, my]; };
      const a = P(80, 650), b = P(88, 690), c = P(92, 725), d = P(118, 760), e = P(150, 795), f = P(215, 805), g = P(290, 822);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]);
      ctx.bezierCurveTo(b[0], b[1], c[0], c[1], d[0], d[1]);
      ctx.bezierCurveTo(e[0], e[1], f[0], f[1], g[0], g[1]);
      glowStroke(h, pulse * 0.9, 0.8);
    }
    // face contour
    trace(FACE_OUT, 0.55, true);
    glowStroke(h, pulse, 1);
    M(FG.cx - FG.rx, FG.cy - FG.ry, 0.55); const x0 = mx, y0 = my;
    M(FG.cx + FG.rx, FG.cy + FG.ry, 0.55);
    const g = ctx.createLinearGradient(x0, y0, mx, my);
    g.addColorStop(0, hsla(h - 8, 100, 90, 1)); g.addColorStop(0.4, hsla(h, 100, 72, 0.95));
    g.addColorStop(0.7, hsla(h + 48, 100, 68, 0.9)); g.addColorStop(1, hsla(h, 100, 64, 0.85));
    ctx.lineWidth = 1.4 * pxs; ctx.globalAlpha = clamp(0.7 + 0.3 * pulse, 0, 1); ctx.strokeStyle = g; ctx.stroke();
    ctx.globalAlpha = 1;
  }

  function drawFeatures(t, h, open) {
    ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    const glow = cur.glow, lift = cur.twist * 7 + voice * 3;
    // brows
    ctx.lineWidth = 1.3 * pxs; ctx.strokeStyle = hsla(h, 100, 74, 0.10 + 0.34 * glow);
    for (const s of [-1, 1]) {
      M(AX + s * 102, 442 - lift * 0.4, 0.8); const x0 = mx, y0 = my;
      M(AX + s * 64, 418 - lift, 0.9); const xc = mx, yc = my;
      M(AX + s * 24, 432 - lift * 0.6, 0.9);
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.quadraticCurveTo(xc, yc, mx, my); ctx.stroke();
    }
    // eyes: dark sockets, lids, an iris that follows the pointer
    const sprite = getSprite(h);
    for (const s of [-1, 1]) {
      M(AX + s * 62, 474, 0.85);
      const cx = mx, cy = my, ew = 40 * sc, eh = 17 * sc * open + 0.5;
      ctx.globalCompositeOperation = 'source-over';
      ctx.save(); ctx.translate(cx, cy); ctx.scale(1, 0.55);
      const sg = ctx.createRadialGradient(0, 0, 0, 0, 0, ew * 1.35);
      sg.addColorStop(0, 'rgba(2,6,22,0.62)'); sg.addColorStop(1, 'rgba(2,6,22,0)');
      ctx.fillStyle = sg; ctx.beginPath(); ctx.arc(0, 0, ew * 1.35, 0, TAU); ctx.fill();
      ctx.restore();
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineWidth = 1.4 * pxs; ctx.strokeStyle = hsla(h, 100, 80, 0.30 + 0.5 * glow);
      ctx.beginPath(); ctx.moveTo(cx - ew, cy); ctx.quadraticCurveTo(cx, cy - eh * 2.1, cx + ew, cy); ctx.stroke();
      ctx.lineWidth = 1 * pxs; ctx.strokeStyle = hsla(h, 100, 72, 0.16 + 0.2 * glow);
      ctx.beginPath(); ctx.moveTo(cx - ew, cy); ctx.quadraticCurveTo(cx, cy + eh * 1.2, cx + ew, cy); ctx.stroke();
      if (open > 0.18) {
        const ix = cx + gx * 9 * sc * 1.6, iy = cy - eh * 0.2 + gy * 5 * sc * 1.6, is = Math.max(5, 34 * sc) * pxs;
        ctx.globalAlpha = clamp((0.4 + 0.55 * glow) * open, 0, 1);
        ctx.drawImage(sprite, ix - is / 2, iy - is / 2, is, is);
        ctx.globalAlpha = 1;
      }
    }
    // nose
    ctx.lineWidth = 1 * pxs; ctx.strokeStyle = hsla(h, 100, 72, 0.12 + 0.12 * glow);
    for (const s of [-1, 1]) {
      M(AX + s * 5, 490, 0.95); const x0 = mx, y0 = my;
      M(AX + s * 18, 540, 1); const xc = mx, yc = my;
      M(AX + s * 27, 566, 1); const x1 = mx, y1 = my;
      M(AX + s * 18, 580, 1); const xd = mx, yd = my;
      M(AX + s * 6, 572, 1);
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.quadraticCurveTo(xc, yc, x1, y1); ctx.quadraticCurveTo(xd, yd, mx, my); ctx.stroke();
    }
    // mouth: follows her voice
    const gap = clamp(voice * 0.9 + (curState === 'speaking' ? 0.1 : 0), 0, 1) * 22;
    const w = 42 - voice * 4, smile = 4 - gap * 0.15, cyM = 612;
    M(AX - w, cyM - smile, 1); const lx = mx, ly = my;
    M(AX + w, cyM - smile, 1); const rx = mx, ry = my;
    M(AX, cyM - 9 - gap * 0.5, 1); const ux = mx, uy = my;
    M(AX, cyM + 11 + gap * 0.9, 1); const dx = mx, dy = my;
    if (gap > 1.5) {
      ctx.beginPath(); ctx.moveTo(lx, ly); ctx.quadraticCurveTo(ux, uy, rx, ry); ctx.quadraticCurveTo(dx, dy, lx, ly);
      ctx.fillStyle = hsla(h, 100, 38, 0.28 + 0.2 * voice); ctx.fill();
      const ms = (26 + gap * 1.6) * sc * 3 * pxs / 3;
      ctx.globalAlpha = clamp(0.25 + voice * 0.5, 0, 1);
      ctx.drawImage(sprite, (lx + rx) / 2 - ms, (ly + ry) / 2 - ms / 2 + gap * sc * 0.4, ms * 2, ms);
      ctx.globalAlpha = 1;
    }
    ctx.lineWidth = 1.4 * pxs;
    ctx.strokeStyle = hsla(h, 100, 78, 0.40 + 0.35 * glow);
    ctx.beginPath(); ctx.moveTo(lx, ly); ctx.quadraticCurveTo(ux, uy, rx, ry); ctx.stroke();
    ctx.strokeStyle = hsla(h, 100, 72, 0.28 + 0.3 * glow);
    ctx.beginPath(); ctx.moveTo(lx, ly); ctx.quadraticCurveTo(dx, dy, rx, ry); ctx.stroke();
  }

  function drawEars(t, h) {
    ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round';
    for (const s of [-1, 1]) {
      M(AX + s * 128, 505, 0.25);
      const ex = mx, ey = my, a0 = s < 0 ? Math.PI / 2 : -Math.PI / 2, a1 = s < 0 ? Math.PI * 1.5 : Math.PI / 2;
      ctx.lineWidth = 1.6 * pxs; ctx.strokeStyle = hsla(h, 100, 74, 0.55);
      ctx.beginPath(); ctx.ellipse(ex, ey, 22 * sc, 60 * sc, 0, a0, a1); ctx.stroke();
      ctx.lineWidth = 1 * pxs; ctx.strokeStyle = hsla(h, 100, 70, 0.28);
      ctx.beginPath(); ctx.ellipse(ex + s * 3 * sc, ey, 11 * sc, 33 * sc, 0, a0, a1); ctx.stroke();
      // hoop earring, swinging from the lobe
      M(AX + s * 134, 566, 0.25);
      const ax = mx, ay = my;
      const ang = Math.sin(t * 1.4 + s) * 0.05 + (curState === 'speaking' ? Math.sin(t * 16 + s) * 0.03 * voice : 0) - yawS * 0.4;
      ctx.save(); ctx.translate(ax, ay); ctx.rotate(ang);
      ctx.beginPath(); ctx.ellipse(0, 55 * sc, 28 * sc, 55 * sc, 0, 0, TAU);
      ctx.lineWidth = 4.5 * pxs; ctx.strokeStyle = hsla(h, 100, 60, 0.12); ctx.stroke();
      ctx.lineWidth = 1.5 * pxs; ctx.strokeStyle = hsla(h, 100, 76, 0.62); ctx.stroke();
      const sp = getSprite(h), sz = 6 * pxs;
      ctx.globalAlpha = 0.8; ctx.drawImage(sp, -sz / 2, 110 * sc - sz / 2, sz, sz); ctx.globalAlpha = 1;
      ctx.restore();
    }
  }

  function draw(t) {
    const dt = Math.min(0.05, Math.max(0, t - lastT)); lastT = t;
    const h = cur.hue;
    sc = Math.min(W / IW, H / IH) * 0.97;
    OX = CX - AX * sc; OY = CY - 480 * sc + H * 0.012;
    pxs = clamp(sc / 0.11, 0.8, 1.7);

    // gaze + head motion: look at the pointer, drift when alone, glance up while thinking
    const wantX = curState === 'thinking' ? -0.35 : (hoverT ? gazeTX : Math.sin(t * 0.23) * 0.3);
    const wantY = curState === 'thinking' ? -0.45 : (hoverT ? gazeTY : Math.sin(t * 0.31 + 1) * 0.12);
    const kg = 1 - Math.exp(-dt * 4);
    gx += (wantX - gx) * kg; gy += (wantY - gy) * kg;
    yawS = gx * 0.16 + Math.sin(t * 0.32) * 0.04;
    pitchS = gy * 0.10 + Math.sin(t * 0.27 + 1) * 0.02 - voice * 0.03;
    breS = 1 + 0.005 * Math.sin(t * 1.4) + voice * 0.004 + hover * 0.006;

    if (t > nextBlink) { blinkStart = t; nextBlink = t + 2.2 + Math.random() * 4.5; }
    const bp = (t - blinkStart) / 0.17, blink = bp >= 0 && bp <= 1 ? Math.sin(bp * Math.PI) : 0;
    const open = (curState === 'thinking' ? 0.78 : 1) * (1 - blink * 0.95);
    const pulse = (0.88 + 0.12 * Math.sin(t * 2.0) + voice * 0.3) * cur.rim;

    updateNodes(t, dt);

    // soft halo behind her
    ctx.globalCompositeOperation = 'lighter';
    const hg = ctx.createRadialGradient(CX, CY - H * 0.05, 0, CX, CY - H * 0.05, H * 0.5);
    hg.addColorStop(0, hsla(h, 100, 50, 0.10 * cur.glow)); hg.addColorStop(1, hsla(h, 100, 45, 0));
    ctx.fillStyle = hg; ctx.fillRect(0, 0, W, H);

    drawDisc(t, h, pulse);
    drawOrbits(t, h, false);
    drawFills(t, h);
    drawMesh(h);
    drawOutlines(t, h, pulse);
    drawFeatures(t, h, open);
    drawEars(t, h);
    drawOrbits(t, h, true);
    ctx.globalAlpha = 1;
  }

  return { draw: draw, hitRadius: () => Math.min(W, H) * 0.46, linkCircle: () => [CX, CY - H * 0.05, Math.min(W, H) * 0.42] };
})();

function draw(t, rot) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  ctx.globalCompositeOperation = 'source-over';
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, W, H);
  if (visual === 'face') {
    Face.draw(t);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    return;
  }
  const h = cur.hue;
  const Rr = R * (1 - cur.shrink + voice * 0.035 + 0.012 * Math.sin(t * 1.5) + hover * 0.05);
  drawSphere(t, rot, Rr, h, cur.amp + voice * 0.5, getSprite(h));
  ctx.globalCompositeOperation = 'source-over';
}

// ---------------------------------------------------------------------------
// State, panel and input (driven by Python)
// ---------------------------------------------------------------------------
const TITLES = { thinking: 'Reasoning…', listening: 'Listening…', speaking: 'Speaking…', idle: 'Ready' };
let curState = 'idle', panelOn = false;

function syncLabel() {
  const el = $('name');
  el.textContent = (panelOn || curState === 'idle') ? 'Freeda' : curState.charAt(0).toUpperCase() + curState.slice(1);
}
function setState(name) {
  if (!STATES[name]) return;
  target = name; curState = name;
  $('title').textContent = TITLES[name] || 'Reasoning…';
  syncLabel();
  if (name === 'idle') Object.assign(cur, STATES.idle);
}
function setVisual(name) {
  if (name !== 'orb' && name !== 'face') return;
  visual = name;
  document.body.classList.toggle('face', name === 'face');
  syncLabel();
  requestAnimationFrame(drawLink);
}
function cycleVisual() {
  const a = api();
  if (a && a.cycle_visual) a.cycle_visual();
  else setVisual(visual === 'orb' ? 'face' : 'orb');
}
function setRoute(label) { $('rt').textContent = label || ''; }
function setOrbSize(px) {
  document.documentElement.style.setProperty('--orb', px + 'px');
  resize(); drawLink();
  if (radialOn) renderRadialApps();
}
function setPanel(on) {
  const wasOpen = panelOn;
  panelOn = !!on;
  if (panelOn && !wasOpen) document.body.classList.remove('card-hidden');
  document.body.classList.toggle('open', panelOn);
  syncLabel();
  if (panelOn) { sizeMw(); requestAnimationFrame(drawLink); setTimeout(drawLink, 220); }
}
function setLog(lines) {
  const ul = $('log');
  ul.textContent = '';
  (lines || []).forEach((s) => { const li = document.createElement('li'); li.textContent = s; ul.appendChild(li); });
  requestAnimationFrame(drawLink);
}
function setReply(text, isErr, isHtml) {
  const el = $('reply');
  if (isHtml) {
    el.innerHTML = text || '';
  } else {
    el.textContent = text || '';
  }
  el.classList.toggle('err', !!isErr);
  el.scrollTop = 0;
  document.body.classList.toggle('has-reply', !!text);
  requestAnimationFrame(drawLink);
}
function setBusy(on) {
  const q = $('q');
  $('dock').classList.toggle('busy', !!on);
  q.disabled = !!on;
  q.placeholder = on ? 'Freeda is working…' : 'Ask or send a command…';
}

// dot on the card's top-right corner, linked to the globe's rim (or her head)
function linkCircle() {
  return visual === 'face' ? Face.linkCircle() : [CX, CY, R * 1.06];
}
// The orb's box in this document's coordinates. When the orb is split into its
// own window it sits at this window's bottom-right corner, so the link still
// meets its rim (decision 0075).
function orbRect() {
  if (!IS_SURFACE) return cv.getBoundingClientRect();
  const o = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--orb')) || 131;
  return { left: window.innerWidth - o, top: window.innerHeight - o, width: o, height: o };
}
function drawLink() {
  // The prompt box has no orb in its window (decision 0078), so there is no
  // rim to draw the link to.
  if (IS_PANEL || !panelOn || document.body.classList.contains('card-hidden')) return;
  const c = $('card').getBoundingClientRect(), o = orbRect();
  const dx = c.right + 3, dy = c.top + 3;
  const lc = linkCircle(), ox = o.left + lc[0], oy = o.top + lc[1], rr = lc[2];
  const ang = Math.atan2(dy - oy, dx - ox);
  const ex = ox + Math.cos(ang) * rr, ey = oy + Math.sin(ang) * rr;
  $('lp').setAttribute('d', 'M ' + dx.toFixed(1) + ' ' + dy.toFixed(1) + ' L ' + ex.toFixed(1) + ' ' + ey.toFixed(1));
  $('ld').setAttribute('cx', dx.toFixed(1)); $('ld').setAttribute('cy', dy.toFixed(1));
}

// small waveform in the card header
const mw = $('mw'), PRW = [];
for (let i = 0; i < 48; i++) PRW.push(Math.random());
function sizeMw() {
  const d = Math.min(2, window.devicePixelRatio || 1);
  mw._dpr = d;
  mw.width = Math.max(1, Math.floor((mw.clientWidth || 74) * d));
  mw.height = Math.max(1, Math.floor((mw.clientHeight || 20) * d));
}
function drawMiniWave(t, level, hue) {
  const g = mw.getContext('2d'), d = mw._dpr || 1;
  g.setTransform(d, 0, 0, d, 0, 0);
  const w = mw.clientWidth || 74, h = mw.clientHeight || 20, bars = 26;
  g.clearRect(0, 0, w, h);
  g.lineCap = 'round'; g.lineWidth = 1.4;
  for (let i = 0; i < bars; i++) {
    const u = (i / (bars - 1)) * 2 - 1;
    const env = Math.exp(-u * u * 2.2);
    const anim = 0.5 + 0.5 * Math.sin(t * (5 + level * 12) + i * 1.3) * Math.sin(t * 2.3 + i * 0.7);
    const mix = PRW[i % 48] * (1 - level) + anim * level;
    const a = env * (0.1 + 0.9 * mix) * (0.35 + 0.65 * Math.max(level, 0.25));
    const x = (i + 0.5) * w / bars, half = Math.max(1, a * h * 0.5);
    g.strokeStyle = hsla(hue, 100, 72, 0.35 + 0.65 * env);
    g.beginPath(); g.moveTo(x, h / 2 - half); g.lineTo(x, h / 2 + half); g.stroke();
  }
}

// quick input
function api() { return window.pywebview && window.pywebview.api ? window.pywebview.api : null; }
function notifyFocus(focused) { const a = api(); if (a && a.focus_changed) a.focus_changed(!!focused, WHO); }
function notifyActivate() { const a = api(); if (a && a.activate) a.activate(WHO); }
let userActivated = false;
window.addEventListener('pointerdown', (ev) => {
  userActivated = true;
  // A press on the orb or a marker must not also open the prompt box: the orb's
  // click owns the fan, each marker runs its own action, and right click (or
  // Ask) is the explicit way to flip the panel.
  const onMarker = ev.target && ev.target.closest ? ev.target.closest('.radial-app') : null;
  if (IS_SURFACE) {
    // This window only exists while the box or the fan is up; a press on it is
    // engagement, except on a marker (that marker owns the press).
    if (!onMarker) { notifyFocus(true); notifyActivate(); }
    return;
  }
  if (IS_SPLIT) {
    // The orb window becoming key is not a loss of focus for the surface, so
    // report it even when the press is on the orb. Only a press beside the orb
    // opens the box.
    notifyFocus(true);
    if (!inside(ev) && !onMarker) notifyActivate();
    return;
  }
  if (!radialOn && !inside(ev) && !onMarker) notifyFocus(true);
}, true);
window.addEventListener('focus', () => {
  // Two windows: keep the surface's claim on focus intact when the orb window
  // takes the keyboard. One window: unchanged behaviour.
  if (IS_SPLIT) notifyFocus(true);
  else if (userActivated && !radialOn) notifyFocus(true);
});
window.addEventListener('blur', () => notifyFocus(false));
$('hide-card').addEventListener('click', (ev) => {
  ev.stopPropagation();
  document.body.classList.add('card-hidden');
});
$('vis').addEventListener('click', (ev) => { ev.stopPropagation(); cycleVisual(); });
async function send() {
  const q = $('q'), text = q.value.trim();
  if (!text || q.disabled) return;
  q.value = '';
  document.body.classList.remove('card-hidden');
  requestAnimationFrame(drawLink);
  const a = api();
  if (!a || !a.ask) return;
  try {
    const res = await a.ask(text);
    if (res && res.error) setReply(res.error, true);
  } catch (e) { setReply(String(e), true); }
}
$('send').addEventListener('click', send);
$('q').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') send();
  if (e.key === 'Escape') $('q').blur();
});
$('q').addEventListener('focus', () => { const a = api(); if (a && a.focus_input) a.focus_input(); });

// The app markers open their app: Python starts it on the first click and
// brings an already-running one to the front on the next. Either way the
// markers refresh soon after, so the highlight and the front scale follow.
function runApp(id) {
  const a = api();
  if (!a || !a.run_app) return;
  Promise.resolve(a.run_app(id))
    .then(() => { setTimeout(pollAppStates, 250); setTimeout(pollAppStates, 1000); })
    .catch(() => {});
}

// The Ask marker and the orb's right click are the same toggle: the prompt box
// flips visible or hidden. On the single window the app fan is left as it is so
// the two can be up together; the split launcher closes the fan when the box
// opens (decision 0078).
function togglePrompt() {
  const a = api();
  const opening = !panelOn;
  if (a && a.toggle_panel) a.toggle_panel();
  else setPanel(opening);
  if (!opening) {
    // Drop focus off anything the box held, so keys and Enter cannot land on a
    // control the user can no longer see.
    const el = document.activeElement;
    if (el && el.blur && el !== document.body) el.blur();
    return;
  }
  const q = $('q');
  if (q) requestAnimationFrame(() => { try { q.focus(); } catch (e) {} });
}

// The orb's left click swings the app fan open or shut and leaves the prompt
// box alone; app entries stay decorative until their actions are wired up.
function inside(ev) {
  if (IS_SURFACE) return false;        // no orb in this window
  const r = cv.getBoundingClientRect();
  const rad = visual === 'face' ? Face.hitRadius() : R * 1.25;
  return Math.hypot(ev.clientX - (r.left + CX), ev.clientY - (r.top + CY)) <= rad;
}
document.addEventListener('mousemove', (ev) => {
  const on = inside(ev), r = cv.getBoundingClientRect();
  hoverT = on ? 1 : 0;
  gazeTX = clamp((ev.clientX - (r.left + CX)) / (r.width * 0.6), -1, 1);
  gazeTY = clamp((ev.clientY - (r.top + CY)) / (r.height * 0.6), -1, 1);
  document.body.style.cursor = on ? 'pointer' : 'default';
});
document.addEventListener('mouseleave', () => { hoverT = 0; });
document.addEventListener('click', (ev) => {
  if (!inside(ev)) return;
  kick = 1;
  const a = api();
  const opening = !radialOn;
  // The orb is the launcher: a left click swings the app fan open or shut and
  // leaves the prompt box alone, so the panel and the fan can share the window.
  // Dismiss-first: Python closes the prompt box if it is up, else flips the fan.
  if (a && a.orb_click) a.orb_click();
  else if (a && a.toggle_radial) a.toggle_radial();
  else setRadial(opening);
});
document.addEventListener('contextmenu', (ev) => {
  if (!inside(ev)) return;
  ev.preventDefault();
  // Right click flips the prompt box too; the orb/face switch moved to the
  // card's eye button (and the Api), so it no longer shadows the launcher.
  togglePrompt();
});
document.addEventListener('keydown', (ev) => {
  // Escape closes the prompt box and the fan from any launcher window. The
  // input's own handler only blurs; the event then bubbles up to here.
  if (ev.key !== 'Escape') return;
  const a = api();
  if (a && a.dismiss) a.dismiss();
  else if (radialOn) setRadial(false);
});

const WAVE_LEVEL = { idle: 0.1, listening: 0.55, thinking: 0.3, speaking: 0.9 };
let last = performance.now(), t = 0, rot = 0, cloudRot = 0;
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now; t += dt;

  const k = 1 - Math.exp(-dt * 2.5);
  const S = STATES[target];
  let hue;
  if (IS_SURFACE) {
    // No orb in this window: only the card's hue and waveform follow the state.
    curHue += (S.hue - curHue) * k;
    hue = curHue;
  } else {
    for (const key in S) cur[key] += (S[key] - cur[key]) * k;
    updateVoice(t, dt, target);
    kick *= Math.exp(-dt * 5);
    voice = Math.max(voice, kick * 0.85);
    hover += (hoverT - hover) * (1 - Math.exp(-dt * 8));
    rot += dt * cur.spin;
    // The constellation turns a touch faster than the globe, matching the feel
    // of the workspace left panel that it is ported from.
    cloudRot += dt * (0.45 + cur.spin * 0.9);
    hue = cur.hue;
    draw(t, rot);
  }
  document.documentElement.style.setProperty('--h', hue.toFixed(1));
  if (panelOn) drawMiniWave(t, clamp((WAVE_LEVEL[curState] || 0.2) * 0.6 + (IS_SURFACE ? 0 : voice * 0.8), 0, 1), hue);

  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script>
</body></html>
"""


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
