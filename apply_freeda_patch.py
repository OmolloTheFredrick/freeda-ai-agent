#!/usr/bin/env python3
"""Apply the Recent Work widget + responsive layout changes to freeda.py.

    python3 apply_freeda_patch.py [path/to/freeda.py]

Every anchor is verified first; nothing is written unless all of them match
exactly once. A backup is saved next to the file as freeda.py.bak.
Put recent_work.py in the same folder as freeda.py.
"""
import shutil
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Small find/replace edits (old -> new). Each `old` must occur exactly once.
# ---------------------------------------------------------------------------
EDITS = [
    # docstring
    (
        "Five frameless, always-on-top pywebview windows:",
        "Six frameless, always-on-top pywebview windows (Recent Work sits under News):",
    ),
    # import
    (
        "import jira_client  # noqa: E402\n",
        "import jira_client  # noqa: E402\nimport recent_work  # noqa: E402\n",
    ),
    # window global
    (
        "orb_window: Optional[webview.Window] = None\n",
        "orb_window: Optional[webview.Window] = None\nrecent_window: Optional[webview.Window] = None\n",
    ),
    # close-all covers the new window
    (
        "for w in (orb_window, news_window, jira_window, sys_window, bar_window):",
        "for w in (orb_window, recent_window, news_window, jira_window, sys_window, bar_window):",
    ),
    # orb: press L to re-apply the layout (e.g. after plugging in a monitor)
    (
        "class OrbApi:\n    def ask(self, text: str) -> Dict[str, Any]:\n",
        "class OrbApi:\n"
        "    def relayout(self) -> None:\n"
        "        try:\n"
        "            apply_layout()\n"
        "        except Exception:  # noqa: BLE001\n"
        "            traceback.print_exc()\n"
        "\n"
        "    def ask(self, text: str) -> Dict[str, Any]:\n",
    ),
    (
        "  if (e.key === '0') { demo = !demo; demoT = 0; }\n",
        "  if (e.key === '0') { demo = !demo; demoT = 0; }\n"
        "  if (e.key === 'l' || e.key === 'L') pywebview.api.relayout();\n",
    ),
    # clock & weather bar: compact so it fits the column width
    (".cell { padding: 0 22px; white-space: nowrap; }", ".cell { padding: 0 14px; white-space: nowrap; }"),
    ("#date { font-size: 14px; color: #dbe8ff; }", "#date { font-size: 13px; color: #dbe8ff; }"),
    ("#time { font-size: 21px;", "#time { font-size: 20px;"),
    (
        "align-items: center; gap: 14px;\n  padding: 0 22px 0 20px;",
        "align-items: center; gap: 10px;\n  padding: 0 16px 0 12px;",
    ),
    ("#icon { flex: none; width: 52px; height: 52px; }", "#icon { flex: none; width: 44px; height: 44px; }"),
    (
        "#wtext { min-width: 0; line-height: 1.22; }",
        "#wtext { min-width: 0; overflow: hidden; line-height: 1.22; }\n"
        "@media (max-width: 430px) { #hl { display: none; } }",
    ),
    ("#temp { font-size: 25px;", "#temp { font-size: 23px;"),
    ("#hl { font-size: 10.5px;", "#hl { white-space: nowrap; font-size: 10.5px;"),
    (
        "{ weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }",
        "{ weekday: 'short', month: 'short', day: 'numeric' }",
    ),
]

# ---------------------------------------------------------------------------
# Replacement for everything from `def main()` to the end of the file.
# ---------------------------------------------------------------------------
NEW_TAIL = r'''# ===========================================================================
# Layout
# ===========================================================================
LAYOUT_GAP = 10
SIDE_FRACTION = 0.28      # each side column is this share of the usable width...
SIDE_MIN = 400            # ...clamped to this range
SIDE_MAX = 460
BAR_PAD = 10              # transparent glow padding inside the clock bar's window
NEWS_FRACTION = 0.58      # News gets this share of the left column, Recent Work the rest
RECENT_MIN = 280
SYS_MIN = 300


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

    rem = avail - bar_vis - 2 * g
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
    }


def apply_layout() -> None:
    """Re-fit every window to the current screen (orb key: L)."""
    lay = compute_layout()
    for name, win in (
        ("bar", bar_window), ("sys", sys_window), ("jira", jira_window),
        ("news", news_window), ("recent", recent_window), ("orb", orb_window),
    ):
        if win is None:
            continue
        x, y, w, h = lay[name]
        try:
            win.resize(w, h)
            win.move(x, y)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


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
    global bar_window, sys_window, jira_window, news_window, recent_window, orb_window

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

    bar_window = webview.create_window(
        "Clock & Weather", html=bar_page,
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        js_api=BarApi(), **geom("bar"), **kwargs,
    )
    sys_window = webview.create_window(
        "System", html=SYS_PAGE,
        frameless=True, easy_drag=False, on_top=True, resizable=True,
        js_api=SysApi(), **geom("sys"), **kwargs,
    )
    jira_window = webview.create_window(
        "Jira", html=jira_page,
        frameless=True, easy_drag=False, on_top=True, resizable=True,
        js_api=JiraApi(), **geom("jira"), **kwargs,
    )
    news_window = webview.create_window(
        "News", html=render_news_page([], "Starting…", active_tab, active_sub, False),
        frameless=True, easy_drag=False, on_top=True, resizable=True,
        js_api=NewsApi(), **geom("news"), **kwargs,
    )
    recent_window = webview.create_window(
        "Recent Work", html=recent_work.PAGE,
        frameless=True, easy_drag=False, on_top=True, resizable=True,
        js_api=recent_work.Api(), **geom("recent"), **kwargs,
    )
    recent_work.attach(recent_window, stop_event, _close_all)
    orb_window = webview.create_window(
        "Freeda", html=ORB_PAGE,
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        js_api=OrbApi(), **geom("orb"), **kwargs,
    )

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

    bar_window.events.loaded += on_bar_loaded
    sys_window.events.loaded += on_sys_loaded
    jira_window.events.loaded += on_jira_loaded
    news_window.events.loaded += on_news_loaded
    recent_window.events.loaded += on_recent_loaded
    orb_window.events.loaded += on_orb_loaded

    try:
        webview.start(debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
'''


def apply(source: str) -> str:
    problems = []
    for i, (old, _new) in enumerate(EDITS, 1):
        n = source.count(old)
        if n != 1:
            problems.append(f"  edit {i}: expected 1 match, found {n}: {old[:70]!r}")
    if source.count("def main() -> None:") != 1:
        problems.append("  could not find a single `def main() -> None:`")
    if problems:
        raise SystemExit("Nothing written - these anchors did not match:\n" + "\n".join(problems))

    for old, new in EDITS:
        source = source.replace(old, new)
    head = source[: source.index("def main() -> None:")]
    return head + NEW_TAIL


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "freeda.py")
    if not target.exists():
        raise SystemExit(f"{target} not found - run this next to freeda.py or pass its path.")
    if not (target.parent / "recent_work.py").exists():
        print("note: recent_work.py is not next to freeda.py yet - copy it there before running.")
    patched = apply(target.read_text(encoding="utf-8"))
    shutil.copy2(target, target.with_suffix(".py.bak"))
    target.write_text(patched, encoding="utf-8")
    print(f"patched {target}  (backup: {target.with_suffix('.py.bak').name})")


if __name__ == "__main__":
    main()
