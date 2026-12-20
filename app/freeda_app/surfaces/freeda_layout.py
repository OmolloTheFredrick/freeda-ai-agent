"""Freeda's layout mathematics: screen areas, window geometry and drag injection.

Extracted from ``freeda``. Mostly pure functions; the few state reads go
through ``_facade()``."""
from __future__ import annotations

import traceback
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.freeda") or sys.modules.get("freeda")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.freeda", fromlist=["x"])


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, v))


def get_screen_area() -> Dict[str, int]:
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
        s = _facade().webview.screens[0]
        w, h = int(s.width), int(s.height)
    except Exception:  # noqa: BLE001
        w, h = 1512, 982
    return {"ux": 0, "uy": 38, "uw": w, "uh": h - 38 - 70, "cx": w // 2}


def compute_layout() -> Dict[str, Tuple[int, int, int, int]]:
    """(x, y, width, height) per window, sized from the screen so everything fits.

        left column          centre        right column
        News                 Orb           System
        Recent Work          (aligned)     Jira
                             [launcher orb, bottom-right corner]
    """
    a = _facade().get_screen_area()
    ux, uy, uw, uh = a["ux"], a["uy"], a["uw"], a["uh"]
    m, g = _facade().SCREEN_MARGIN, _facade().LAYOUT_GAP
    side = _facade()._clamp(round(uw * _facade().SIDE_FRACTION), _facade().SIDE_MIN, _facade().SIDE_MAX)
    avail = max(300, uh - 2 * m)

    # Top-Right Column (System + Jira)
    right_x = ux + uw - m - side
    top = uy + m
    
    # Calculate Jira's Y position first, because we need to align News with it
    mini_reserve = (_facade().MINI_SIZE - _facade().MINI_GLOW) + g - m
    rem_right = avail - 2 * g - mini_reserve
    sys_h = _facade()._clamp(int(rem_right * 0.50), _facade().SYS_MIN, max(_facade().SYS_MIN, rem_right - 260))
    jira_h = max(160, rem_right - sys_h)
    sys_y = top
    jira_y = sys_y + sys_h + g

    # Top-Left Column (News + Recent Work)
    left_x = ux + m
    
    # News stops exactly one gap above where Jira starts
    news_h = jira_y - g - top
    
    # Recent Work fills the rest of the left column
    recent_y = jira_y
    recent_h = avail - news_h - g
    
    # Center Column (Weather + Orb)
    orb_w = _facade()._clamp(uw - 2 * (side + m + g), 320, _facade().ORB_WIDTH)
    orb_h = min(_facade().ORB_HEIGHT, avail)
    orb_x = a["cx"] - orb_w // 2
    orb_y = uy + (uh - orb_h) // 2

    # Weather bar sits directly above the orb
    bar_w = orb_w + 2 * _facade().BAR_PAD
    bar_x = orb_x - _facade().BAR_PAD
    bar_y = orb_y - _facade().BAR_HEIGHT - g

    # Workspace overlay: hidden until the bar's grid button raises it.
    ws_w = _facade()._clamp(int(uw * 0.86), 900, 1280)
    ws_h = _facade()._clamp(int(uh * 0.88), 620, 900)
    ws_x = ux + (uw - ws_w) // 2
    ws_y = uy + (uh - ws_h) // 2

    return {
        "bar":    (bar_x, bar_y, bar_w, _facade().BAR_HEIGHT),
        "sys":    (right_x, sys_y, side, sys_h),
        "jira":   (right_x, jira_y, side, jira_h),
        "news":   (left_x, top, side, news_h),
        "recent": (left_x, recent_y, side, recent_h),
        "orb":    (orb_x, orb_y, orb_w, orb_h),
        "mini":   (ux + uw - _facade().MINI_SIZE, uy + uh - _facade().MINI_SIZE, _facade().MINI_SIZE, _facade().MINI_SIZE),
        "workspace": (ws_x, ws_y, ws_w, ws_h),
    }


def mini_geometry(expanded: bool, radial: bool = False) -> Tuple[int, int, int, int]:
    """Launcher rect anchored at bottom-right, sized for orb, panel, or app fan."""
    a = _facade().get_screen_area()
    right, bottom = a["ux"] + a["uw"], a["uy"] + a["uh"]
    if not radial and not expanded:
        return (right - _facade().MINI_SIZE, bottom - _facade().MINI_SIZE, _facade().MINI_SIZE, _facade().MINI_SIZE)
    max_w = max(_facade().MINI_SIZE, a["uw"] - 2 * _facade().SCREEN_MARGIN)
    max_h = max(_facade().MINI_SIZE, a["uh"] - 2 * _facade().SCREEN_MARGIN)
    panel_w = min(_facade().MINI_PANEL_W + _facade().MINI_PANEL_GAP + _facade().MINI_SIZE, max_w) if expanded else _facade().MINI_SIZE
    panel_h = max(_facade().MINI_SIZE, _facade().MINI_PANEL_H) if expanded else _facade().MINI_SIZE
    radial_size = min(_facade().MINI_RADIAL_SIZE, max_w, max_h) if radial else _facade().MINI_SIZE
    w = max(panel_w, radial_size)
    h = max(panel_h, radial_size)
    return (right - w, bottom - h, w, h)


def mini_panel_geometry() -> Tuple[int, int, int, int]:
    """Rect for the prompt-box window: card + quick input, left of the orb (0078)."""
    a = _facade().get_screen_area()
    right, bottom = a["ux"] + a["uw"], a["uy"] + a["uh"]
    max_w = max(_facade().MINI_SIZE, a["uw"] - 2 * _facade().SCREEN_MARGIN)
    # The same card width the single-window launcher gives the panel: the
    # expanded window minus the clear space and the orb.
    w = min(_facade().MINI_PANEL_W + _facade().MINI_SIZE - 4, max_w)
    h = max(_facade().MINI_SIZE, _facade().MINI_PANEL_H)
    gap = 19   # keeps the card just clear of the orb (orb left minus 19)
    return (right - _facade().MINI_SIZE - gap - w, bottom - h, w, h)


def media_dock_anchor() -> Tuple[int, int]:
    """Anchor the compact media controls beside the launcher orb or its panel."""
    x, y, _w, _h = _facade().mini_geometry(False)
    if _facade().mini_orb.panel_open:
        px, py, pw, _ph = _facade().mini_geometry(True)
        return px + pw - 14, py - 44 - 6
    return x + 16, y + 37


def apply_layout() -> None:
    """Re-fit every window to the current screen (orb key: L)."""
    lay = _facade().compute_layout()
    for name, win in (
        ("bar", _facade().bar_window), ("sys", _facade().sys_window), ("jira", _facade().jira_window),
        ("news", _facade().news_window), ("recent", _facade().recent_window), ("orb", _facade().orb_window),
        ("mini", _facade().mini_window),
    ):
        if win is None:
            continue
        x, y, w, h = lay[name]
        if name == "mini":
            x, y, w, h = _facade().mini_geometry(_facade().mini_orb.panel_open, _facade().mini_orb.radial_open)
        try:
            win.resize(w, h)
            win.move(x, y)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def _stackable_windows() -> List[Tuple[str, Optional[_facade().webview.Window]]]:
    """Every window the launcher orb raises/lowers.

    On the dashboard that is the whole desktop set (the big orb is last, so it
    ends up on top); in `full` the big orb is the only other window.
    """
    if _facade().WINDOW_MODE == "dashboard":
        return [
            ("bar", _facade().bar_window), ("sys", _facade().sys_window), ("jira", _facade().jira_window),
            ("news", _facade().news_window), ("recent", _facade().recent_window), ("orb", _facade().orb_window),
        ]
    return [("orb", _facade().orb_window)]


def _inject_drag(win: Optional[_facade().webview.Window]) -> None:
    if win is None:
        return
    try:
        win.evaluate_js(_facade().DRAG_JS)
    except Exception:  # noqa: BLE001
        pass

