"""The mini orb's window plumbing, placement and interaction state machine.

Extracted from ``mini_orb`` — the window attachment, JS evaluation, geometry
placement and expand/collapse logic. The module state (windows, flags,
generations) stays in the facade where tests patch it; every access here goes
through ``_facade()`` — reads and writes alike.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.mini_orb") or sys.modules.get("mini_orb")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.mini_orb", fromlist=["x"])

def attach(win: Any, widgets: Callable[[], List[Tuple[str, Any]]],
           geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None,
           orb_size: int = 131) -> None:
    _facade().window, _facade()._widgets, _facade()._geometry, _orb_size = win, widgets, geometry, orb_size


def attach_surface(win: Any,
                   geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None) -> None:
    """Attach the window that carries the app fan."""
    _facade().surface, _surface_geometry = win, geometry


def attach_panel(win: Any,
                 geometry: Optional[Callable[..., Tuple[int, int, int, int]]] = None) -> None:
    """Attach the window that carries the prompt box (card + quick input)."""
    _facade().panelwin, _panel_geometry = win, geometry


def current_geometry() -> Optional[Tuple[int, int, int, int]]:
    with _facade()._panel_lock:
        if not _facade()._geometry:
            return None
        try:
            return _facade()._geometry(_facade().panel_open, _facade().radial_open)
        except TypeError:
            return _facade()._geometry(_facade().panel_open)


def _eval(win: Any, code: str) -> None:
    if win is None:
        return
    try:
        win.evaluate_js(code)
    except Exception:
        pass


def _js(code: str) -> None:
    """Run JS in the orb window."""
    _facade()._eval(_facade().window, code)


def _js_surface(code: str) -> None:
    """Run JS in the app-fan window."""
    if _facade().SPLIT:
        _facade()._eval(_facade().surface, code)


def _js_panel(code: str) -> None:
    """Run the prompt-box JS in whichever window owns it."""
    if _facade().SPLIT:
        _facade()._eval(_facade().panelwin, code)
    else:
        _facade()._js(code)


def _js_fan(code: str) -> None:
    """Run the app-fan JS in whichever window owns it.

    Split out, the fan is painted by the `surface` page; on the single window the
    one window paints it, so the flag-off path must still receive these calls.
    """
    if _facade().SPLIT:
        _facade()._eval(_facade().surface, code)
    else:
        _facade()._js(code)


def _js_all(code: str) -> None:
    """Run JS in every launcher window that exists."""
    _facade()._js(code)
    _facade()._js_surface(code)
    _facade()._eval(_facade().panelwin, code)


# ---------------------------------------------------------------------------
# Panel: visibility rules and _facade().window geometry
# ---------------------------------------------------------------------------
def _want_panel() -> bool:
    # A hide the user asked for wins over the automatic rules. Otherwise the
    # prompt box follows state, focus and the linger timer. On the single-_facade().window
    # launcher the fan and the box can still be up together; in the split
    # launcher they are mutually exclusive (decision 0078).
    if _facade()._panel_hidden:
        return False
    return bool(
        _facade()._geometry is not None
        and _facade().window is not None
        and (_facade()._state in ("listening", "thinking", "speaking") or _facade()._mini_focused
             or time.monotonic() < _facade()._linger_until)
    )


def _want_surface() -> bool:
    """The fan window is only up while the app fan is showing."""
    return bool(_facade().radial_open)


def _want_panel_window() -> bool:
    """The prompt-box window is only up while the box is showing."""
    return bool(_facade().panel_open)


def use_split(on: bool) -> None:
    """Run the launcher as several windows: a fixed orb, a fan and the box."""
    _facade().SPLIT = bool(on)


def _place() -> None:
    """Fit the launcher to the current panel/fan state."""
    if _facade().SPLIT and (_facade().surface is not None or _facade().panelwin is not None):
        _facade()._place_surface()
        _facade()._place_panel()
    else:
        _facade()._place_single()


def _place_single() -> None:
    """Fit the launcher window to the current panel/fan state.

    Identical rects are skipped: the panel/fan toggles ask to settle more than
    once, and each real resize makes the webview reflow and repaint the orb, so
    re-asserting the same frame only adds flicker.
    """
    if _facade().window is None or _facade()._geometry is None:
        return
    try:
        x, y, w, h = _facade()._geometry(_facade().panel_open, _facade().radial_open)
    except TypeError:
        x, y, w, h = _facade()._geometry(_facade().panel_open)
    rect = (int(x), int(y), int(w), int(h))

    def work() -> None:
        if rect == _facade()._last_place:
            return
        try:
            # One native frame change, anchored bottom-right, with both the
            # synchronous display and the resize animation off (_facade().RESIZE_DISPLAYS,
            # _facade().RESIZE_ANIMATES) so the orb keeps its screen corner instead of being
            # painted at the _facade().window's top-left or sliding there.
            try:
                ns = _facade()._ns_window(_facade().window)
                if ns is None:
                    raise RuntimeError("native window unavailable")
                from AppKit import NSMakeRect, NSScreen  # type: ignore
                screen = NSScreen.screens()[0].frame()
                cocoa_y = screen.origin.y + screen.size.height - (y + h)
                ns.setFrame_display_animate_(
                    NSMakeRect(screen.origin.x + x, cocoa_y, w, h),
                    _facade().RESIZE_DISPLAYS, _facade().RESIZE_ANIMATES,
                )
            except Exception:
                _facade().window.resize(w, h)
                _facade().window.move(x, y)
            _facade()._last_place = rect

        except Exception as exc:
            print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)

    _facade()._on_main(work)


def _place_surface() -> None:
    """Fit the app-fan window to the current state.

    The orb window never resizes (decision 0075); this window grows only for the
    fan, always anchored bottom-right, and is ordered out while the fan is down,
    so it never blocks clicks at rest. The prompt box has its own window
    (decision 0078), so opening the box never resizes this one.
    """
    if _facade().surface is None or _facade()._surface_geometry is None:
        return
    try:
        x, y, w, h = _facade()._surface_geometry(False, _facade().radial_open)
    except TypeError:
        x, y, w, h = _facade()._surface_geometry(False)
    rect = (int(x), int(y), int(w), int(h))
    shown = _facade()._want_surface()

    def work() -> None:
        ns = _facade()._ns_window(_facade().surface)
        if not shown:
            if ns is not None:
                try:
                    ns.orderOut_(None)
                except Exception:
                    pass
            # An ordered-out _facade().window cannot hold key focus; dropping it here means
            # a missing blur event cannot keep the prompt box "focused".
            _facade()._key_windows.discard("surface")
            _facade()._surface_shown = False
            _facade()._last_place = None      # force a refit on the next show
            return
        if ns is not None:
            try:
                if rect != _facade()._last_place or not _facade()._surface_shown:
                    from AppKit import NSMakeRect, NSScreen  # type: ignore
                    screen = NSScreen.screens()[0].frame()
                    cocoa_y = screen.origin.y + screen.size.height - (y + h)
                    ns.setFrame_display_animate_(
                        NSMakeRect(screen.origin.x + x, cocoa_y, w, h),
                        _facade().RESIZE_DISPLAYS, _facade().RESIZE_ANIMATES,
                    )
                ns.setCollectionBehavior_(_facade()._BEHAVIOR)
                ns.setLevel_(_facade().LEVEL_SURFACE)
                ns.orderFrontRegardless()
            except Exception as exc:
                print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)
                return
        else:
            try:
                if rect != _facade()._last_place:
                    _facade().surface.resize(w, h)
                    _facade().surface.move(x, y)
                _facade().surface.show()
            except Exception as exc:
                print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)
                return
        _facade()._last_place = rect
        _facade()._surface_shown = True
        # The orb shares the _facade().surface's bottom-right corner and must stay above
        # it, so the card and the markers never paint over it.
        orb = _facade()._ns_window(_facade().window)
        if orb is not None:
            try:
                orb.setLevel_(_facade().LEVEL_ORB)
                orb.orderFrontRegardless()
            except Exception:
                pass

    _facade()._on_main(work)


def _place_panel() -> None:
    """Fit the prompt-box window to the current state.

    The card and the quick input live here, separate from the fan and the orb
    (decision 0078). The window is ordered out while the box is down, so it
    never blocks clicks at rest, and it never overlaps the fan because the two
    are mutually exclusive (opening one closes the other).
    """
    if _facade().panelwin is None or _facade()._panel_geometry is None:
        return
    try:
        x, y, w, h = _facade()._panel_geometry()
    except TypeError:
        x, y, w, h = _facade()._panel_geometry(_facade().panel_open)
    rect = (int(x), int(y), int(w), int(h))
    shown = _facade()._want_panel_window()

    def work() -> None:
        ns = _facade()._ns_window(_facade().panelwin)
        if not shown:
            if ns is not None:
                try:
                    ns.orderOut_(None)
                except Exception:
                    pass
            _facade()._key_windows.discard("panel")
            _facade()._panel_shown = False
            _facade()._last_panel_place = None      # force a refit on the next show
            return
        if ns is not None:
            try:
                if rect != _facade()._last_panel_place or not _facade()._panel_shown:
                    from AppKit import NSMakeRect, NSScreen  # type: ignore
                    screen = NSScreen.screens()[0].frame()
                    cocoa_y = screen.origin.y + screen.size.height - (y + h)
                    ns.setFrame_display_animate_(
                        NSMakeRect(screen.origin.x + x, cocoa_y, w, h),
                        _facade().RESIZE_DISPLAYS, _facade().RESIZE_ANIMATES,
                    )
                ns.setCollectionBehavior_(_facade()._BEHAVIOR)
                ns.setLevel_(_facade().LEVEL_SURFACE)
                ns.orderFrontRegardless()
            except Exception as exc:
                print(f"[panel] could not resize the prompt-box window: {type(exc).__name__}: {exc}", flush=True)
                return
        else:
            try:
                if rect != _facade()._last_panel_place:
                    _facade().panelwin.resize(w, h)
                    _facade().panelwin.move(x, y)
                _facade().panelwin.show()
            except Exception as exc:
                print(f"[panel] could not resize the prompt-box window: {type(exc).__name__}: {exc}", flush=True)
                return
        _facade()._last_panel_place = rect
        _facade()._panel_shown = True
        # The orb must stay above the box, so the card never paints over it.
        orb = _facade()._ns_window(_facade().window)
        if orb is not None:
            try:
                orb.setLevel_(_facade().LEVEL_ORB)
                orb.orderFrontRegardless()
            except Exception:
                pass

    _facade()._on_main(work)


def _expand() -> None:
    _facade()._js_panel(f"setLog({json.dumps(_facade()._log_lines)})")
    _facade()._js_panel(f"setReply({json.dumps(_facade()._reply[0])}, {json.dumps(_facade()._reply[1])}, {json.dumps(_facade()._reply[2])})")
    _facade()._js_panel(f"setBusy({json.dumps(_facade()._busy)})")
    _facade()._js_panel(f"setRoute({json.dumps(_facade()._route)})")
    _facade()._js_panel(f"setState({json.dumps(_facade()._state)})")
    _facade()._js_panel("setPanel(true)")


def _finish_collapse(generation: int) -> None:
    with _facade()._panel_lock:
        if not _facade().panel_open and generation == _facade()._panel_generation:
            _facade()._place()


def _finish_radial_close(generation: int) -> None:
    # The fan retracts over ~.2 s; only refit the _facade().window to the orb once the
    # markers are home, so the shrink cannot clip them mid-flight. A reopen
    # before the timer fires bumps the generation, so the stale shrink is
    # dropped instead of racing the growing _facade().window.
    with _facade()._panel_lock:
        if not _facade().radial_open and generation == _facade()._radial_generation:
            _facade()._place()


def _collapse(generation: int) -> None:
    # The panel can close while the fan is still up, so the card has to be taken
    # down and the _facade().window refitted to the fan alone.
    _facade()._js_panel("setPanel(false)")
    timer = threading.Timer(0.24, _finish_collapse, args=(generation,))
    timer.daemon = True
    timer.start()


def refresh_panel() -> None:
    with _facade()._panel_lock:
        want = _facade()._want_panel()
        if want == _facade().panel_open:
            return
        _facade().panel_open = want
        _facade()._panel_generation += 1
        if _facade().on_layout:
            threading.Thread(target=_facade().on_layout, daemon=True).start()
        generation = _facade()._panel_generation
        if want:
            if _facade().SPLIT:
                # The box and the fan have separate windows (decision 0078);
                # opening the box retracts the fan so the two never overlap.
                if _facade().radial_open:
                    _facade().set_radial(False)
                _facade()._place_panel()
            else:
                _facade()._place()
            _facade()._expand()
        else:
            _facade()._collapse(generation)
        if _facade().radial_open:
            _facade()._place()


def set_radial(opened: bool) -> bool:
    """Show or hide the decorative app fan around the mini orb."""
    opened = bool(opened)
    with _facade()._panel_lock:
        if opened == _facade().radial_open:
            return _facade().radial_open
        _facade().radial_open = opened
        _facade()._radial_generation += 1
        generation = _facade()._radial_generation
        if opened and _facade().SPLIT:
            # The box and the fan are mutually exclusive (decision 0078): the
            # fan takes the screen alone, so the box stays down until asked.
            _facade()._panel_hidden = True
    _facade()._js_fan(f"setRadial({json.dumps(opened)})")
    _facade().refresh_panel()
    if opened:
        _facade()._place()
    else:
        # Keep the _facade().window at fan size while the markers retract, then refit to
        # the orb: resizing in the same tick clipped the outer markers (see
        # decision 0065). The panel collapse defers its refit the same way.
        timer = threading.Timer(_facade().RADIAL_CLOSE_SECONDS, _finish_radial_close, args=(generation,))
        timer.daemon = True
        timer.start()
    return _facade().radial_open


def toggle_radial() -> bool:
    return _facade().set_radial(not _facade().radial_open)


def toggle_panel() -> bool:
    """Flip the prompt box at the user's request (Ask marker, right click).

    Opening counts as an explicit request, so the box shows even when the
    automatic rules alone would not have brought it up; hiding it sticks until
    the next toggle or the next prompt.
    """
    with _facade()._panel_lock:
        opening = not _facade().panel_open
        _facade()._panel_hidden = not opening
    if opening:
        _facade().set_mini_focus(True)
        if _facade().SPLIT:
            _facade().focus_input()
    else:
        _facade().refresh_panel()
    return opening


# ---------------------------------------------------------------------------
# Orb state, activity log, input
# ---------------------------------------------------------------------------
def set_state(name: str) -> None:
    if name not in ("idle", "listening", "thinking", "speaking"):
        return
    with _facade()._panel_lock:
        _facade()._state = name
        linger = name == "idle" and _facade()._external_prompt
        if linger:
            _facade()._linger_until = time.monotonic() + _facade().LINGER_SECONDS
    if linger:
        timer = threading.Timer(_facade().LINGER_SECONDS, refresh_panel)
        timer.daemon = True
        timer.start()
    _facade()._js_all(f"setState({json.dumps(name)})")
    _facade().refresh_panel()


def set_visual(name: str) -> str:
    """Switch Freeda's look ("orb" or "face"). Returns the active look."""
    name = (name or "").strip().lower()
    if name in _facade().VISUALS:
        _facade().visual = name
        _facade()._js_all(f"setVisual({json.dumps(_facade().visual)})")
    return _facade().visual


def cycle_visual() -> str:
    nxt = _facade().VISUALS[(_facade().VISUALS.index(_facade().visual) + 1) % len(_facade().VISUALS)]
    print(f"[look] {nxt}", flush=True)
    return _facade().set_visual(nxt)


def begin_prompt(source: str) -> None:
    with _facade()._panel_lock:
        _facade()._external_prompt = source != "mini"
        _facade()._linger_until = 0.0
        # A new prompt brings the box back if the user had hidden it.
        _facade()._panel_hidden = False


def set_log(lines: List[str]) -> None:
    _facade()._log_lines = list(lines)
    if _facade().panel_open:
        _facade()._js_panel(f"setLog({json.dumps(_facade()._log_lines)})")


def set_reply(text: str, error: bool = False, is_html: bool = False) -> None:
    _facade()._reply = (text or "", bool(error), bool(is_html))
    if _facade().panel_open:
        _facade()._js_panel(f"setReply({json.dumps(_facade()._reply[0])}, {json.dumps(_facade()._reply[1])}, {json.dumps(_facade()._reply[2])})")


def set_route(label: str) -> None:
    _facade()._route = label or ""
    if _facade().panel_open:
        _facade()._js_panel(f"setRoute({json.dumps(_facade()._route)})")


def set_busy(on: bool) -> None:
    _facade()._busy = bool(on)
    if _facade().panel_open:
        _facade()._js_panel(f"setBusy({json.dumps(_facade()._busy)})")


def set_mini_focus(on: bool) -> None:
    with _facade()._panel_lock:
        _facade()._focus_generation += 1
        generation = _facade()._focus_generation
        if _facade()._focus_timer is not None:
            _facade()._focus_timer.cancel()
            _facade()._focus_timer = None
        if on:
            _facade()._mini_focused = True
            _facade().refresh_panel()
        else:
            _facade()._focus_timer = threading.Timer(0.25, _finish_focus_loss, args=(generation,))
            _facade()._focus_timer.daemon = True
            _facade()._focus_timer.start()


def activate(who: str = "orb") -> None:
    """A press on the launcher: bring the prompt box up."""
    _facade()._key_windows.add(who)
    _facade().set_mini_focus(True)


def report_focus(on: bool, who: str = "orb") -> None:
    """Track which mini window holds key focus, without opening the box.

    The box is opened by a press (``set_mini_focus``), not by focus itself, so
    clicking the orb must not raise it. Moving between the orb window and the
    surface window is not a loss of focus, so the box stays up while either one
    is key (two-window launcher, decision 0075).
    """
    with _facade()._panel_lock:
        if on:
            _facade()._key_windows.add(who)
            if _facade()._focus_timer is not None:
                _facade()._focus_timer.cancel()
                _facade()._focus_timer = None
            return
        _facade()._key_windows.discard(who)
        if _facade()._key_windows:
            return
        _facade()._focus_generation += 1
        generation = _facade()._focus_generation
        if _facade()._focus_timer is not None:
            _facade()._focus_timer.cancel()
        _facade()._focus_timer = threading.Timer(0.25, _finish_focus_loss, args=(generation,))
        _facade()._focus_timer.daemon = True
        _facade()._focus_timer.start()


def _finish_focus_loss(generation: int) -> None:
    with _facade()._panel_lock:
        if generation != _facade()._focus_generation:
            return
        _facade()._mini_focused = False
        _facade()._focus_timer = None
        _facade().refresh_panel()


def on_loaded() -> None:
    """Wire the orb page after it loads."""
    _facade()._js(f"setOrbSize({int(_facade()._orb_size)})")
    _facade()._js(f"setVisual({json.dumps(_facade().visual)})")
    _facade()._js(f"setState({json.dumps(_facade()._state)})")


def on_surface_loaded() -> None:
    """Wire the app-fan page after it loads."""
    _facade()._js_surface(f"setOrbSize({int(_facade()._orb_size)})")
    _facade()._js_surface(f"setVisual({json.dumps(_facade().visual)})")
    _facade()._js_surface(f"setState({json.dumps(_facade()._state)})")
    _facade()._js_surface(f"setRadial({json.dumps(_facade().radial_open)})")
    _facade()._place()


def on_panel_loaded() -> None:
    """Wire the prompt-box page after it loads."""
    _facade()._js_panel(f"setOrbSize({int(_facade()._orb_size)})")
    _facade()._js_panel(f"setVisual({json.dumps(_facade().visual)})")
    _facade()._js_panel(f"setState({json.dumps(_facade()._state)})")
    _facade()._js_panel(f"setLog({json.dumps(_facade()._log_lines)})")
    _facade()._js_panel(f"setReply({json.dumps(_facade()._reply[0])}, {json.dumps(_facade()._reply[1])}, {json.dumps(_facade()._reply[2])})")
    _facade()._js_panel(f"setBusy({json.dumps(_facade()._busy)})")
    _facade()._js_panel(f"setRoute({json.dumps(_facade()._route)})")
    _facade()._js_panel(f"setPanel({json.dumps(_facade().panel_open)})")

    _facade()._place()
