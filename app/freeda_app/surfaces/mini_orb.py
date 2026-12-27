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
# Stackable widgets the user minimized (for example the large orb): stacking
# must not order them back to the front while they are tucked away.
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
    _facade().refresh_panel()


def set_minimized(name: str, on: bool) -> None:
    """Mark a stackable widget minimized (or restored) so stacking leaves it alone."""
    if on:
        _minimized.add(name)
    else:
        _minimized.discard(name)


def hide_panel() -> bool:
    """Hide the prompt box at the user's request. Returns True if it was up."""
    global _panel_hidden
    with _panel_lock:
        if not panel_open:
            return False
        _panel_hidden = True
    _facade().refresh_panel()
    return True


def dismiss() -> bool:
    """Close whatever the launcher has open (the prompt box first, then the fan)."""
    closed = hide_panel()
    if radial_open:
        _facade().set_radial(False)
        closed = True
    return closed


def orb_click() -> str:
    """Dismiss-first orb click: close the box if present, otherwise flip the fan."""
    if hide_panel():
        return "panel-closed"
    return "fan-open" if _facade().toggle_radial() else "fan-closed"


def enable_first_mouse() -> bool:
    """Let the first click on a launcher or large-orb window reach the page."""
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
        _facade()._js_panel("var q = document.getElementById('q'); if (q) q.focus();")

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
        return _facade().toggle_radial()

    def orb_click(self) -> str:
        return _facade().orb_click()

    def dismiss(self) -> bool:
        return _facade().dismiss()

    def toggle_panel(self) -> bool:
        return _facade().toggle_panel()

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
            _facade().report_focus(bool(on), who)
        else:
            _facade().set_mini_focus(bool(on))

    def activate(self, who: str = "orb") -> None:
        _facade().activate(who)

    def cycle_visual(self) -> str:
        return _facade().cycle_visual()

    def set_visual(self, name: str) -> str:
        return _facade().set_visual(name)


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

# Re-exported lazily (PEP 562): the leaf reaches module state back here —
# including writes — so top-level imports would circularly break a direct leaf
# import.
_LEAF_NAMES = {'_collapse': 'freeda_app.surfaces.mini_orb_windows', '_eval': 'freeda_app.surfaces.mini_orb_windows', '_expand': 'freeda_app.surfaces.mini_orb_windows', '_finish_collapse': 'freeda_app.surfaces.mini_orb_windows', '_finish_focus_loss': 'freeda_app.surfaces.mini_orb_windows', '_finish_radial_close': 'freeda_app.surfaces.mini_orb_windows', '_js': 'freeda_app.surfaces.mini_orb_windows', '_js_all': 'freeda_app.surfaces.mini_orb_windows', '_js_fan': 'freeda_app.surfaces.mini_orb_windows', '_js_panel': 'freeda_app.surfaces.mini_orb_windows', '_js_surface': 'freeda_app.surfaces.mini_orb_windows', '_place': 'freeda_app.surfaces.mini_orb_windows', '_place_panel': 'freeda_app.surfaces.mini_orb_windows', '_place_single': 'freeda_app.surfaces.mini_orb_windows', '_place_surface': 'freeda_app.surfaces.mini_orb_windows', '_want_panel': 'freeda_app.surfaces.mini_orb_windows', '_want_panel_window': 'freeda_app.surfaces.mini_orb_windows', '_want_surface': 'freeda_app.surfaces.mini_orb_windows', 'activate': 'freeda_app.surfaces.mini_orb_windows', 'attach': 'freeda_app.surfaces.mini_orb_windows', 'attach_panel': 'freeda_app.surfaces.mini_orb_windows', 'attach_surface': 'freeda_app.surfaces.mini_orb_windows', 'begin_prompt': 'freeda_app.surfaces.mini_orb_windows', 'current_geometry': 'freeda_app.surfaces.mini_orb_windows', 'cycle_visual': 'freeda_app.surfaces.mini_orb_windows', 'on_loaded': 'freeda_app.surfaces.mini_orb_windows', 'on_panel_loaded': 'freeda_app.surfaces.mini_orb_windows', 'on_surface_loaded': 'freeda_app.surfaces.mini_orb_windows', 'refresh_panel': 'freeda_app.surfaces.mini_orb_windows', 'report_focus': 'freeda_app.surfaces.mini_orb_windows', 'set_busy': 'freeda_app.surfaces.mini_orb_windows', 'set_log': 'freeda_app.surfaces.mini_orb_windows', 'set_mini_focus': 'freeda_app.surfaces.mini_orb_windows', 'set_radial': 'freeda_app.surfaces.mini_orb_windows', 'set_reply': 'freeda_app.surfaces.mini_orb_windows', 'set_route': 'freeda_app.surfaces.mini_orb_windows', 'set_state': 'freeda_app.surfaces.mini_orb_windows', 'set_visual': 'freeda_app.surfaces.mini_orb_windows', 'toggle_panel': 'freeda_app.surfaces.mini_orb_windows', 'toggle_radial': 'freeda_app.surfaces.mini_orb_windows', 'use_split': 'freeda_app.surfaces.mini_orb_windows'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    mod = sys.modules.get(__name__)
    if mod is not None:
        return mod
    g = _facade.__globals__

    class _Shim:
        def __getattr__(self, name):
            if name in g:
                return g[name]
            return g["__getattr__"](name)

    return _Shim()
