#!/usr/bin/env python3
"""Add the Freeda launcher orb + desktop/front window stacking to freeda.py.

    python3 apply_mini_orb_patch.py [path/to/freeda.py]

Run it on the freeda.py that already has the Recent Work patch. Put mini_orb.py
next to freeda.py. Every anchor is verified first; nothing is written unless
all of them match exactly once, and a backup is saved as freeda.py.bak2.
"""
import shutil
import sys
from pathlib import Path

EDITS = [
    # import
    (
        "import recent_work  # noqa: E402\n",
        "import recent_work  # noqa: E402\nimport mini_orb  # noqa: E402\n",
    ),
    # window global
    (
        "recent_window: Optional[webview.Window] = None\n",
        "recent_window: Optional[webview.Window] = None\nmini_window: Optional[webview.Window] = None\n",
    ),
    # close-all covers the launcher orb
    (
        "for w in (orb_window, recent_window, news_window, jira_window, sys_window, bar_window):",
        "for w in (mini_window, orb_window, recent_window, news_window, jira_window, sys_window, bar_window):",
    ),
    # big orb -> launcher orb state sync (Python side)
    (
        "class OrbApi:\n    def relayout(self) -> None:\n",
        "class OrbApi:\n"
        "    def state_changed(self, name: str) -> None:\n"
        "        mini_orb.set_state(name)\n"
        "\n"
        "    def relayout(self) -> None:\n",
    ),
    # big orb -> launcher orb state sync (JS side; applyState runs every frame in demo mode, so send changes only)
    (
        "function applyState(name) {\n  if (!STATES[name]) return;\n  target = name;\n",
        "let lastSent = null;\n"
        "function notifyState(name) {\n"
        "  if (name === lastSent) return;\n"
        "  if (window.pywebview && pywebview.api && pywebview.api.state_changed) {\n"
        "    lastSent = name;\n"
        "    pywebview.api.state_changed(name);\n"
        "  }\n"
        "}\n"
        "function applyState(name) {\n  if (!STATES[name]) return;\n  target = name;\n  notifyState(name);\n",
    ),
]

# Replaces everything from `LAYOUT_GAP = 10` to the end of the file.
NEW_TAIL = r'''LAYOUT_GAP = 10
SIDE_FRACTION = 0.28      # each side column is this share of the usable width...
SIDE_MIN = 400            # ...clamped to this range
SIDE_MAX = 460
BAR_PAD = 10              # transparent glow padding inside the clock bar's window
NEWS_FRACTION = 0.58      # News gets this share of the left column, Recent Work the rest
RECENT_MIN = 280
SYS_MIN = 300
MINI_SIZE = 84            # launcher orb window; the sphere itself is ~56 px across
MINI_GLOW = 14            # transparent margin around the sphere inside that window


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, v))


def get_screen_area() -> Dict[str, int]:
    """Usable area of the primary screen (menu bar and Dock excluded), in points,
    with a top-left origin to match pywebview's move(). `cx` is the horizontal
    centre of the full screen."""
    try:
        from AppKit import NSScreen  # type: ignore

        scr = NSScreen.screens()[0]
        f, v = scr.frame(), scr.visibleFrame()
        return {
            "ux": int(v.origin.x - f.origin.x),
            "uy": int((f.origin.y + f.size.height) - (v.origin.y + v.size.height)),
            "uw": int(v.size.width),
            "uh": int(v.size.height),
            "cx": int(f.size.width / 2),
        }
    except Exception:  # noqa: BLE001
        pass
    try:
        s = webview.screens[0]
        w, h = int(s.width), int(s.height)
    except Exception:  # noqa: BLE001
        w, h = 1512, 982
    return {"ux": 0, "uy": 38, "uw": w, "uh": h - 38 - 70, "cx": w // 2}


def compute_layout() -> Dict[str, Tuple[int, int, int, int]]:
    """(x, y, width, height) per window, sized from the screen so everything fits.

        left column      centre        right column
        News             Orb           Clock & weather
        Recent Work                    System
                                       Jira
                                       [launcher orb, bottom-right corner]
    """
    a = get_screen_area()
    ux, uy, uw, uh = a["ux"], a["uy"], a["uw"], a["uh"]
    m, g = SCREEN_MARGIN, LAYOUT_GAP
    side = _clamp(round(uw * SIDE_FRACTION), SIDE_MIN, SIDE_MAX)
    avail = max(300, uh - 2 * m)
    bar_vis = BAR_HEIGHT - 2 * BAR_PAD

    left_x = ux + m
    right_x = ux + uw - m - side
    top = uy + m

    news_h = _clamp(int(avail * NEWS_FRACTION), 300, max(300, avail - g - RECENT_MIN))
    recent_h = max(160, avail - news_h - g)

    # The right column stops above the launcher orb in the bottom-right corner.
    mini_reserve = (MINI_SIZE - MINI_GLOW) + g - m
    rem = avail - bar_vis - 2 * g - mini_reserve
    sys_h = _clamp(int(rem * 0.42), SYS_MIN, max(SYS_MIN, rem - 260))
    jira_h = max(160, rem - sys_h)
    sys_y = top + bar_vis + g
    jira_y = sys_y + sys_h + g

    orb_w = _clamp(uw - 2 * (side + m + g), 320, ORB_WIDTH)
    orb_h = min(ORB_HEIGHT, avail)

    return {
        "bar":    (right_x - BAR_PAD, top - BAR_PAD, side + 2 * BAR_PAD, BAR_HEIGHT),
        "sys":    (right_x, sys_y, side, sys_h),
        "jira":   (right_x, jira_y, side, jira_h),
        "news":   (left_x, top, side, news_h),
        "recent": (left_x, top + news_h + g, side, recent_h),
        "orb":    (a["cx"] - orb_w // 2, uy + (uh - orb_h) // 2, orb_w, orb_h),
        "mini":   (ux + uw - MINI_SIZE, uy + uh - MINI_SIZE, MINI_SIZE, MINI_SIZE),
    }


def apply_layout() -> None:
    """Re-fit every window to the current screen (orb key: L)."""
    lay = compute_layout()
    for name, win in (
        ("bar", bar_window), ("sys", sys_window), ("jira", jira_window),
        ("news", news_window), ("recent", recent_window), ("orb", orb_window),
        ("mini", mini_window),
    ):
        if win is None:
            continue
        x, y, w, h = lay[name]
        try:
            win.resize(w, h)
            win.move(x, y)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def _stackable_windows() -> List[Tuple[str, Optional[webview.Window]]]:
    """Every widget the launcher orb raises/lowers (the big orb is last, so it ends up on top)."""
    return [
        ("bar", bar_window), ("sys", sys_window), ("jira", jira_window),
        ("news", news_window), ("recent", recent_window), ("orb", orb_window),
    ]


# Makes the title block of System / Jira / News draggable (the Recent Work page and
# the orb/bar already carry pywebview-drag-region themselves).
DRAG_JS = (
    "(function(){var h=document.getElementById('head');"
    "if(!h||h.dataset.drag)return;h.dataset.drag='1';"
    "var t=h.firstElementChild;if(!t)return;"
    "t.classList.add('pywebview-drag-region');t.style.flex='1';t.style.alignSelf='stretch';"
    "var s=document.createElement('style');"
    "s.textContent='.pywebview-drag-region *{pointer-events:none}';"
    "document.head.appendChild(s);})();"
)


def _inject_drag(win: Optional[webview.Window]) -> None:
    if win is None:
        return
    try:
        win.evaluate_js(DRAG_JS)
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    global bar_window, sys_window, jira_window, news_window, recent_window, orb_window, mini_window

    kwargs: Dict[str, Any] = {}
    if TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = FALLBACK_BG

    lay = compute_layout()
    print(f"[layout] screen={get_screen_area()}", flush=True)
    for _name, _g in lay.items():
        print(f"[layout] {_name:<7} x={_g[0]} y={_g[1]} w={_g[2]} h={_g[3]}", flush=True)

    def geom(name: str) -> Dict[str, int]:
        x, y, w, h = lay[name]
        return {"x": x, "y": y, "width": w, "height": h}

    bar_page = BAR_PAGE.replace("__LOCALE__", LOCALE).replace(
        "__HOUR12__", "true" if HOUR12 else "false"
    )
    jira_page = JIRA_PAGE.replace("__CSS__", JIRA_CSS)

    # Widgets are NOT on_top: mini_orb puts them at desktop level (behind every other
    # window) and raises them on demand. Only the launcher orb is always on top.
    bar_window = webview.create_window(
        "Clock & Weather", html=bar_page, min_size=(200, 60),
        frameless=True, easy_drag=False, resizable=False,
        js_api=BarApi(), **geom("bar"), **kwargs,
    )
    sys_window = webview.create_window(
        "System", html=SYS_PAGE,
        frameless=True, easy_drag=False, resizable=True,
        js_api=SysApi(), **geom("sys"), **kwargs,
    )
    jira_window = webview.create_window(
        "Jira", html=jira_page,
        frameless=True, easy_drag=False, resizable=True,
        js_api=JiraApi(), **geom("jira"), **kwargs,
    )
    news_window = webview.create_window(
        "News", html=render_news_page([], "Starting…", active_tab, active_sub, False),
        frameless=True, easy_drag=False, resizable=True,
        js_api=NewsApi(), **geom("news"), **kwargs,
    )
    recent_window = webview.create_window(
        "Recent Work", html=recent_work.PAGE,
        frameless=True, easy_drag=False, resizable=True,
        js_api=recent_work.Api(), **geom("recent"), **kwargs,
    )
    recent_work.attach(recent_window, stop_event, _close_all)
    orb_window = webview.create_window(
        "Freeda", html=ORB_PAGE,
        frameless=True, easy_drag=False, resizable=False,
        js_api=OrbApi(), **geom("orb"), **kwargs,
    )
    mini_window = webview.create_window(
        "Freeda Launcher", html=mini_orb.PAGE, min_size=(40, 40),
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        js_api=mini_orb.Api(), **geom("mini"), **kwargs,
    )
    mini_orb.attach(mini_window, _stackable_windows)

    started = {"bar": False, "sys": False, "jira": False, "news": False}
    placed: set = set()

    def place(name: str, win: Optional[webview.Window]) -> None:
        # Position once on first load only, so dragging a widget sticks
        # (the News page reloads on every refresh).
        if win is None or name in placed:
            return
        placed.add(name)
        x, y, _w, _h = lay[name]
        try:
            win.move(x, y)
        except Exception:  # noqa: BLE001
            pass
        mini_orb.apply(mini_orb.mode)   # a freshly shown window starts at the normal level

    def on_bar_loaded() -> None:
        place("bar", bar_window)
        if not started["bar"]:
            started["bar"] = True
            threading.Thread(target=weather_loop, daemon=True).start()

    def on_sys_loaded() -> None:
        place("sys", sys_window)
        _inject_drag(sys_window)
        if not started["sys"]:
            started["sys"] = True
            threading.Thread(target=sys_poll_loop, daemon=True).start()

    def on_jira_loaded() -> None:
        place("jira", jira_window)
        _inject_drag(jira_window)
        if not started["jira"]:
            started["jira"] = True
            threading.Thread(target=jira_poll_loop, daemon=True).start()

    def on_news_loaded() -> None:
        place("news", news_window)
        _inject_drag(news_window)
        if not started["news"]:
            started["news"] = True
            _news_start_refresh()
            threading.Thread(target=news_periodic_loop, daemon=True).start()

    def on_recent_loaded() -> None:
        place("recent", recent_window)
        recent_work.start()

    def on_orb_loaded() -> None:
        place("orb", orb_window)

    def on_mini_loaded() -> None:
        place("mini", mini_window)
        mini_orb.on_loaded()

    bar_window.events.loaded += on_bar_loaded
    sys_window.events.loaded += on_sys_loaded
    jira_window.events.loaded += on_jira_loaded
    news_window.events.loaded += on_news_loaded
    recent_window.events.loaded += on_recent_loaded
    orb_window.events.loaded += on_orb_loaded
    mini_window.events.loaded += on_mini_loaded

    def _post_start() -> None:
        # Windows appear asynchronously; re-assert the stacking a few times at start-up.
        for _ in range(3):
            time.sleep(0.8)
            mini_orb.apply(mini_orb.mode)

    try:
        webview.start(_post_start, debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
'''

TAIL_ANCHOR = "LAYOUT_GAP = 10\n"


def apply(source: str) -> str:
    if "import mini_orb" in source:
        raise SystemExit("freeda.py already has the launcher orb patch - nothing to do.")
    problems = []
    for i, (old, _new) in enumerate(EDITS, 1):
        n = source.count(old)
        if n != 1:
            problems.append(f"  edit {i}: expected 1 match, found {n}: {old[:70]!r}")
    if source.count(TAIL_ANCHOR) != 1:
        problems.append("  could not find a single `LAYOUT_GAP = 10` (is the Recent Work patch applied?)")
    if problems:
        raise SystemExit("Nothing written - these anchors did not match:\n" + "\n".join(problems))

    for old, new in EDITS:
        source = source.replace(old, new)
    return source[: source.index(TAIL_ANCHOR)] + NEW_TAIL


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "freeda.py")
    if not target.exists():
        raise SystemExit(f"{target} not found - run this next to freeda.py or pass its path.")
    if not (target.parent / "mini_orb.py").exists():
        print("note: mini_orb.py is not next to freeda.py yet - copy it there before running.")
    patched = apply(target.read_text(encoding="utf-8"))
    backup = target.with_name(target.name + ".bak2")
    shutil.copy2(target, backup)
    target.write_text(patched, encoding="utf-8")
    print(f"patched {target}  (backup: {backup.name})")


if __name__ == "__main__":
    main()
