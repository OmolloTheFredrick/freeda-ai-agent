"""Freeda launcher orb: window stacking, reasoning panel and quick input.

A small glowing globe (launcher-icon size) that floats above everything at the
bottom-right of the screen. It mirrors the state of the big orb (idle / listening /
thinking / speaking) and controls where the other widgets sit:

    click 1  ->  big orb jumps in front of everything
    click 2  ->  every widget jumps in front of everything
    click 3  ->  every widget drops to desktop level (visible only on the
                 desktop, behind all other windows); the launcher orb stays on top
    ...and the cycle repeats. Widgets start in the "desktop level" state.

Reasoning panel: it is visible while Freeda is listening, thinking or speaking, or
while the mini orb window has focus. The X hides the reasoning card while leaving the
prompt input available.

How the stacking works (macOS): each widget's NSWindow level is switched between
  LEVEL_DESKTOP  just above the desktop icons, below every normal window
  LEVEL_FRONT    above normal windows, Dock and floating panels
  LEVEL_ORB      the launcher orb, always the top-most of ours
Windows also join all Spaces so the widgets follow you between desktops.

Wiring (freeda.py):
    mini_window = webview.create_window("Freeda Launcher", html=mini_orb.PAGE,
                                        js_api=mini_orb.Api(), ...)
    mini_orb.attach(mini_window, lambda: [("bar", bar_window), ..., ("orb", orb_window)],
                    geometry=mini_geometry, orb_size=MINI_SIZE)   # geometry(expanded) -> (x, y, w, h)
    mini_orb.on_ask = lambda text: assistant.ask(text, source="mini")
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Window levels
# ---------------------------------------------------------------------------
def _desktop_level() -> int:
    """Level just above the Finder desktop icons (so widgets stay clickable)."""
    try:
        from Quartz import CGWindowLevelForKey, kCGDesktopIconWindowLevelKey  # type: ignore
        return int(CGWindowLevelForKey(kCGDesktopIconWindowLevelKey)) + 1
    except Exception:  # noqa: BLE001
        # INT32_MIN + 1 (min) + 20 (desktop) + 20 (desktop icons) + 1
        return -2147483648 + 1 + 20 + 20 + 1


LEVEL_DESKTOP = _desktop_level()
LEVEL_FRONT = 24   # kCGMainMenuWindowLevel: above normal windows, Dock, floating panels
LEVEL_ORB = 25     # kCGStatusWindowLevel: always above the widgets

# CanJoinAllSpaces | Stationary | IgnoresCycle | FullScreenAuxiliary
_BEHAVIOR = (1 << 0) | (1 << 4) | (1 << 6) | (1 << 8)

STACK_BACK, STACK_ORB, STACK_ALL = 0, 1, 2
STACK_NAMES = {STACK_BACK: "desktop", STACK_ORB: "orb in front", STACK_ALL: "all in front"}

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
window: Any = None
mode: int = STACK_BACK
panel_open = False
on_ask: Optional[Callable[[str], Dict[str, Any]]] = None
on_layout: Optional[Callable[[], None]] = None
_widgets: Callable[[], List[Tuple[str, Any]]] = lambda: []
_geometry: Optional[Callable[[bool], Tuple[int, int, int, int]]] = None
_orb_size = 131
_state = "idle"
_busy = False
_mini_focused = False
_external_prompt = False
_linger_until = 0.0
LINGER_SECONDS = 8.0
_focus_timer: Optional[threading.Timer] = None
_focus_generation = 0
_panel_generation = 0
_log_lines: List[str] = []
_reply: Tuple[str, bool] = ("", False)
_route = ""
_lock = threading.Lock()
_panel_lock = threading.RLock()
_warned: set = set()


def attach(win: Any, widgets: Callable[[], List[Tuple[str, Any]]],
           geometry: Optional[Callable[[bool], Tuple[int, int, int, int]]] = None,
           orb_size: int = 131) -> None:
    """`widgets()` returns [(name, window), ...] for every stackable widget; the big
    orb must be named "orb" (it is the one raised in STACK_ORB mode). `geometry(expanded)`
    returns the launcher window's (x, y, w, h); without it the panel is disabled."""
    global window, _widgets, _geometry, _orb_size
    window, _widgets, _geometry, _orb_size = win, widgets, geometry, orb_size


def current_geometry() -> Optional[Tuple[int, int, int, int]]:
    with _panel_lock:
        return _geometry(panel_open) if _geometry else None


def _js(code: str) -> None:
    if window is None:
        return
    try:
        window.evaluate_js(code)
    except Exception:  # noqa: BLE001  (not loaded yet, or closing)
        pass


# ---------------------------------------------------------------------------
# Panel: visibility rules and window geometry
# ---------------------------------------------------------------------------
def _want_panel() -> bool:
    return bool(
        _geometry is not None
        and window is not None
        and (_state in ("listening", "thinking", "speaking") or _mini_focused
             or time.monotonic() < _linger_until)
    )


def _place(expanded: bool) -> None:
    if window is None or _geometry is None:
        return
    x, y, w, h = _geometry(expanded)

    def work() -> None:
        try:
            # Apply one non-animated native frame change. Separate resize/move calls
            # cause WebKit to paint an intermediate frame at the old anchor.
            try:
                ns = _ns_window(window)
                if ns is None:
                    raise RuntimeError("native window unavailable")
                from AppKit import NSMakeRect, NSScreen  # type: ignore
                screen = NSScreen.screens()[0].frame()
                cocoa_y = screen.origin.y + screen.size.height - (y + h)
                ns.setFrame_display_animate_(
                    NSMakeRect(screen.origin.x + x, cocoa_y, w, h), True, False
                )
            except Exception:  # noqa: BLE001  (fall back on non-macOS backends)
                window.resize(w, h)
                window.move(x, y)
        except Exception as exc:  # noqa: BLE001
            print(f"[panel] could not resize the launcher window: {type(exc).__name__}: {exc}", flush=True)

    _on_main(work)


def _expand() -> None:
    _place(True)
    _js(f"setLog({json.dumps(_log_lines)})")
    _js(f"setReply({json.dumps(_reply[0])}, {json.dumps(_reply[1])})")
    _js(f"setBusy({json.dumps(_busy)})")
    _js(f"setRoute({json.dumps(_route)})")
    _js(f"setState({json.dumps(_state)})")
    _js("setPanel(true)")


def _finish_collapse(generation: int) -> None:
    with _panel_lock:
        if not panel_open and generation == _panel_generation:
            _place(False)


def _collapse(generation: int) -> None:
    _js("setPanel(false)")
    timer = threading.Timer(0.24, _finish_collapse, args=(generation,))
    timer.daemon = True
    timer.start()


def refresh_panel() -> None:
    """Open or close the panel to match the current stack mode and Freeda state."""
    global panel_open, _panel_generation
    with _panel_lock:
        # Read visibility inputs under the same lock used by state changes.
        want = _want_panel()
        if want == panel_open:
            return
        panel_open = want
        _panel_generation += 1
        if on_layout:
            threading.Thread(target=on_layout, daemon=True).start()
        generation = _panel_generation
        if want:
            _expand()
        else:
            _collapse(generation)


# ---------------------------------------------------------------------------
# Orb state, activity log, input (called from assistant.py / the big orb)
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
    _js(f"setState({json.dumps(name)})")
    refresh_panel()


def begin_prompt(source: str) -> None:
    """Keep a reply from the larger orb readable briefly after Freeda returns idle."""
    global _external_prompt, _linger_until
    with _panel_lock:
        _external_prompt = source != "mini"
        _linger_until = 0.0


def set_log(lines: List[str]) -> None:
    global _log_lines
    _log_lines = list(lines)
    if panel_open:
        _js(f"setLog({json.dumps(_log_lines)})")


def set_reply(text: str, error: bool = False) -> None:
    global _reply
    _reply = (text or "", bool(error))
    if panel_open:
        _js(f"setReply({json.dumps(_reply[0])}, {json.dumps(_reply[1])})")


def set_route(label: str) -> None:
    """Which engine is answering (e.g. "PyClaw · TokenHarbor · tools"), pinned in the card header."""
    global _route
    _route = label or ""
    if panel_open:
        _js(f"setRoute({json.dumps(_route)})")


def set_busy(on: bool) -> None:
    global _busy
    _busy = bool(on)
    if panel_open:
        _js(f"setBusy({json.dumps(_busy)})")


def set_mini_focus(on: bool) -> None:
    """Show the reasoning panel while the mini orb window has focus."""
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
            # WebKit briefly reports blur while the native window is resizing or
            # focusing its input. Debounce it so the panel doesn't collapse/reopen.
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
    """Call from the launcher window's `loaded` event to push the current state."""
    _js(f"setOrbSize({int(_orb_size)})")
    _js(f"setState({json.dumps(_state)})")


# ---------------------------------------------------------------------------
# Native window access
# ---------------------------------------------------------------------------
def _on_main(fn: Callable[[], None]) -> None:
    try:
        from PyObjCTools import AppHelper  # type: ignore
        AppHelper.callAfter(fn)
    except Exception:  # noqa: BLE001
        fn()


def _ns_window(win: Any) -> Any:
    """The NSWindow behind a pywebview window (None if it can't be found)."""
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
    except Exception:  # noqa: BLE001
        pass
    try:  # fallback: match by title
        from AppKit import NSApplication  # type: ignore
        for w in NSApplication.sharedApplication().windows():
            if str(w.title()) == str(getattr(win, "title", "")):
                return w
    except Exception:  # noqa: BLE001
        pass
    title = str(getattr(win, "title", "?"))
    if title not in _warned:
        _warned.add(title)
        print(f"[stack] could not find the native window for {title!r}", flush=True)
    return None


def apply(new_mode: int) -> None:
    """Put the widgets and the launcher orb at the levels for `new_mode`."""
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
            except Exception:  # noqa: BLE001
                pass

    _on_main(work)
    refresh_panel()   # the panel only exists in the "everything at the back" state


def cycle() -> int:
    nxt = (mode + 1) % 3
    print(f"[stack] {STACK_NAMES[nxt]}", flush=True)
    apply(nxt)
    return nxt


def focus_input() -> None:
    """Let the panel's input take keyboard focus even though our app may be in the background."""
    def work() -> None:
        try:
            from AppKit import NSApplication  # type: ignore
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        except Exception:  # noqa: BLE001
            pass
        ns = _ns_window(window)
        if ns is not None:
            try:
                ns.makeKeyAndOrderFront_(None)
            except Exception:  # noqa: BLE001
                pass
    _on_main(work)


class Api:
    """JS bridge for the launcher orb (stateless on purpose)."""

    def toggle(self) -> None:
        cycle()

    def ask(self, text: str) -> Dict[str, Any]:
        if on_ask is None:
            return {"reply": "", "error": "Freeda isn't ready yet."}
        return on_ask(text)

    def focus_input(self) -> None:
        focus_input()

    def focus_changed(self, on: bool) -> None:
        set_mini_focus(on)


# ---------------------------------------------------------------------------
# Page: the globe (same look and animation as the big orb) + reasoning panel
# ---------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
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

/* Reasoning card + quick input (left of the globe) */
#panel {
  flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 8px;
  margin: 0 0 12px 4px;
  opacity: 0; transform: none;
  pointer-events: none; transition: opacity .18s ease;
}
body.open #panel { opacity: 1; pointer-events: auto; }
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
#hide-card {
  flex: none; width: 22px; height: 22px; padding: 0; border-radius: 50%; cursor: pointer;
  color: #9fb3d4; background: rgba(255,255,255,.06); border: 1px solid rgba(170,195,235,.22);
  font: 15px/20px -apple-system, BlinkMacSystemFont, sans-serif;
}
#hide-card:hover { color: #fff; background: rgba(255,255,255,.14); }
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

/* Globe */
#orbbox { position: relative; flex: none; width: var(--orb); height: var(--orb); }
#c { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
#name {
  position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
  font-size: calc(var(--R) * .38); font-weight: 500; letter-spacing: .01em;
  color: hsl(var(--h), 100%, 82%); text-shadow: 0 0 10px hsla(var(--h), 100%, 62%, .8);
  pointer-events: none; transition: color .5s;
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
  <div id="orbbox"><canvas id="c"></canvas><div id="name">Freeda</div></div>
</div>
<script>
const $ = (id) => document.getElementById(id);
const TAU = Math.PI * 2;
const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
const hsla = (h, s, l, a) => 'hsla(' + h.toFixed(1) + ',' + s + '%,' + l + '%,' + clamp(a, 0, 1).toFixed(3) + ')';

const cv = $('c'), ctx = cv.getContext('2d');
let W = 0, H = 0, DPR = 1, CX = 0, CY = 0, R = 28;
function resize() {
  DPR = Math.min(2, window.devicePixelRatio || 1);
  W = cv.clientWidth || 131; H = cv.clientHeight || 131;
  cv.width = Math.max(1, Math.floor(W * DPR));
  cv.height = Math.max(1, Math.floor(H * DPR));
  CX = W / 2; CY = H / 2;
  R = Math.min(W, H) / 3;
  document.documentElement.style.setProperty('--R', R.toFixed(1) + 'px');
}
window.addEventListener('resize', () => { resize(); drawLink(); });
resize();

// Same state table as the big orb.
const STATES = {
  idle:      { hue: 214, amp: 0.10, spin: 0.16, arc: 0.35, web: 0.55, glow: 0.75, rim: 0.80, shrink: 0.00, twist: 0 },
  listening: { hue: 192, amp: 0.18, spin: 0.28, arc: 0.60, web: 0.70, glow: 0.90, rim: 1.00, shrink: 0.04, twist: 0 },
  thinking:  { hue: 268, amp: 0.30, spin: 1.00, arc: 1.60, web: 1.00, glow: 1.00, rim: 0.95, shrink: 0.02, twist: 1 },
  speaking:  { hue: 200, amp: 0.20, spin: 0.42, arc: 0.80, web: 0.85, glow: 1.00, rim: 1.00, shrink: 0.00, twist: 0 },
};
const cur = Object.assign({}, STATES.idle);
let target = 'idle';

const N_P = 240, GA = Math.PI * (3 - Math.sqrt(5));
const pts = [];
for (let i = 0; i < N_P; i++) {
  const y = 1 - 2 * i / (N_P - 1), r = Math.sqrt(1 - y * y), th = GA * i;
  pts.push({ x: Math.cos(th) * r, y: y, z: Math.sin(th) * r,
             rad: 0.8 + 0.2 * Math.random(), ph: Math.random() * TAU, s: 0.6 + Math.random() * 0.9 });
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
  const cosA = Math.cos(rot), sinA = Math.sin(rot);
  const twistAmt = cur.twist * Math.sin(t * 0.7) * 1.6;
  for (let i = 0; i < N_P; i++) {
    const p = pts[i];
    const tw = twistAmt * p.y, ct = Math.cos(tw), st = Math.sin(tw);
    let x = p.x * ct - p.z * st, z = p.x * st + p.z * ct, y = p.y;
    const n = Math.sin(x * 3.1 + t * 1.7 + p.ph * 0.15) * Math.sin(y * 2.7 - t * 1.3) * Math.sin(z * 3.3 + t * 1.1);
    const d = p.rad * (1 + energy * 0.22 * n + voice * 0.08 * Math.sin(y * 9 - t * 10 + p.ph * 0.1));
    x *= d; y *= d; z *= d;
    const X = x * cosA + z * sinA, Z = -x * sinA + z * cosA;
    const Y2 = y * cosT - Z * sinT, Z2 = y * sinT + Z * cosT;
    const persp = 1 / (1 - Z2 * 0.16);
    const depth = clamp((Z2 + 1) / 2, 0, 1);
    const sz = (2 + p.s * 2.6) * persp * scale * (1 + voice * 0.35) * 1.5;
    ctx.globalAlpha = clamp((0.2 + 0.8 * depth) * (0.4 + 0.6 * p.rad) * (0.6 + cur.glow * 0.4), 0, 1);
    ctx.drawImage(sprite, CX + X * Rr * persp - sz / 2, CY + Y2 * Rr * persp - sz / 2, sz, sz);
  }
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

function draw(t, rot) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  ctx.globalCompositeOperation = 'source-over';
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, W, H);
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
  // "Freeda" while the panel is open (it already names the state); otherwise the state is shown on the globe.
  const el = $('name');
  el.textContent = (panelOn || curState === 'idle') ? 'Freeda' : curState.charAt(0).toUpperCase() + curState.slice(1);
}
function setState(name) {
  if (!STATES[name]) return;
  target = name; curState = name;
  $('title').textContent = TITLES[name] || 'Reasoning…';
  syncLabel();
  // Snapping back to idle is instant so the orb never sticks in 'speaking' if a frame was missed.
  if (name === 'idle') Object.assign(cur, STATES.idle);
}
function setRoute(label) { $('rt').textContent = label || ''; }
function setOrbSize(px) {
  document.documentElement.style.setProperty('--orb', px + 'px');
  resize(); drawLink();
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
function setReply(text, isErr) {
  const el = $('reply');
  el.textContent = text || '';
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

// dot on the card's top-right corner, linked to the globe's rim
function drawLink() {
  if (!panelOn || document.body.classList.contains('card-hidden')) return;
  const c = $('card').getBoundingClientRect(), o = cv.getBoundingClientRect();
  const dx = c.right + 3, dy = c.top + 3;
  const ox = o.left + CX, oy = o.top + CY, rr = R * 1.06;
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
function notifyFocus(focused) { const a = api(); if (a && a.focus_changed) a.focus_changed(!!focused); }
let userActivated = false;
window.addEventListener('pointerdown', () => { userActivated = true; notifyFocus(true); }, true);
window.addEventListener('focus', () => { if (userActivated) notifyFocus(true); });
window.addEventListener('blur', () => notifyFocus(false));
$('hide-card').addEventListener('click', (ev) => {
  ev.stopPropagation();
  document.body.classList.add('card-hidden');
});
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

// globe interaction: only the sphere itself toggles the window stack
function inside(ev) {
  const r = cv.getBoundingClientRect();
  return Math.hypot(ev.clientX - (r.left + CX), ev.clientY - (r.top + CY)) <= R * 1.25;
}
document.addEventListener('mousemove', (ev) => {
  const on = inside(ev);
  hoverT = on ? 1 : 0;
  document.body.style.cursor = on ? 'pointer' : 'default';
});
document.addEventListener('mouseleave', () => { hoverT = 0; });
document.addEventListener('click', (ev) => {
  if (!inside(ev)) return;
  kick = 1;
  const a = api();
  if (a && a.focus_changed) a.focus_changed(true);
  if (a && a.toggle) a.toggle();
});

const WAVE_LEVEL = { idle: 0.1, listening: 0.55, thinking: 0.3, speaking: 0.9 };
let last = performance.now(), t = 0, rot = 0;
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now; t += dt;
  const k = 1 - Math.exp(-dt * 2.5);
  const S = STATES[target];
  for (const key in S) cur[key] += (S[key] - cur[key]) * k;
  updateVoice(t, dt, target);
  kick *= Math.exp(-dt * 5);
  voice = Math.max(voice, kick * 0.85);
  hover += (hoverT - hover) * (1 - Math.exp(-dt * 8));
  rot += dt * cur.spin;
  document.documentElement.style.setProperty('--h', cur.hue.toFixed(1));
  draw(t, rot);
  if (panelOn) drawMiniWave(t, clamp((WAVE_LEVEL[curState] || 0.2) * 0.6 + voice * 0.8, 0, 1), cur.hue);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script>
</body></html>
"""
