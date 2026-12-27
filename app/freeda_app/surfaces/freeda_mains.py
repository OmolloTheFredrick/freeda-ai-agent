"""Freeda's entry points: the orb, mini and desktop mains.

Extracted from ``freeda`` — the surface bootstrapping family. Everything
they touch (state, helpers, other leaves) resolves through ``_facade()``.
"""
from __future__ import annotations

import base64
import os
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.freeda") or sys.modules.get("freeda")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.freeda", fromlist=["x"])


def _main_orb() -> None:
    """Run only the big orb page, with its full UI (`freeda wake`).

    The launcher orb, the desktop widgets, and the workspace are not created,
    so the orb stands alone: it shows its state, takes input, uses the mic,
    switches modes, speaks, and runs turns.
    """
    _facade().WINDOW_MODE = "orb"

    kwargs: Dict[str, Any] = {}
    if _facade().TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = _facade().FALLBACK_BG

    print(f"[layout] screen={_facade().get_screen_area()}", flush=True)
    print("[layout] orb only (freeda wake)", flush=True)

    x, y, w, h = _facade().compute_layout()["orb"]
    _facade().orb_window = _facade().webview.create_window(
        "Freeda", html=_facade().ORB_PAGE,
        frameless=True, easy_drag=False, resizable=False,
        js_api=_facade().OrbApi(), x=x, y=y, width=w, height=h, **kwargs,
    )
    _facade().assistant.configure(
        client=_facade()._client, orb_window=lambda: _facade().orb_window, system_prompt=_facade().SYSTEM_PROMPT,
        close_all=_facade()._close_all_soon, relayout=_facade()._relayout_orb, minimize=_facade()._minimize_orb,
    )
    threading.Thread(target=lambda: _facade().assistant.Z._kokoro_model(), daemon=True).start()

    def on_orb_loaded() -> None:
        try:
            _facade().orb_window.move(x, y)
        except Exception:  # noqa: BLE001
            pass
        # Float the orb above other apps, as it does on the dashboard.
        _facade().mini_orb.raise_window(_facade().orb_window, _facade().mini_orb.LEVEL_ORB)

    _facade().orb_window.events.loaded += on_orb_loaded

    try:
        _facade().webview.start(debug=False)
    finally:
        _facade().stop_event.set()


def _main_mini() -> None:
    """Run just the launcher orb, with its full panel and quick input.

    This is `freeda wake mini`: the orb shows its state, takes input, speaks,
    and runs turns, but the clock/system/jira/news/recent/orb and workspace
    windows are never created. With nothing else to stack, the orb no longer
    controls the other widgets' layering -- clicking it keeps it in front
    (see ``mini_orb.standalone``).
    """
    _facade().WINDOW_MODE = "mini"

    kwargs: Dict[str, Any] = {}
    if _facade().TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = _facade().FALLBACK_BG

    print(f"[layout] screen={_facade().get_screen_area()}", flush=True)
    print("[layout] launcher orb only (freeda wake mini)", flush=True)

    split = _facade()._mini_split_enabled()
    _facade().mini_orb.use_split(split)

    # The fan and the prompt box each get their own window, so the orb window
    # can stay one fixed size and opening the box never moves the fan. All start
    # hidden: each is ordered in only while it is showing (decisions 0075, 0078).
    _facade().mini_surface_window = None
    _facade().mini_panel_window = None
    if split:
        sx, sy, sw, sh = _facade().mini_geometry(False)
        _facade().mini_surface_window = _facade().webview.create_window(
            "Freeda Launcher Fan", html=_facade().mini_orb.SURFACE_PAGE, min_size=(40, 40),
            frameless=True, easy_drag=False, on_top=True, resizable=False,
            hidden=True, js_api=_facade().mini_orb.Api(), x=sx, y=sy, width=sw, height=sh, **kwargs,
        )
        px, py, pw, ph = _facade().mini_panel_geometry()
        _facade().mini_panel_window = _facade().webview.create_window(
            "Freeda Launcher Prompt", html=_facade().mini_orb.PANEL_PAGE, min_size=(40, 40),
            frameless=True, easy_drag=False, on_top=True, resizable=False,
            hidden=True, js_api=_facade().mini_orb.Api(), x=px, y=py, width=pw, height=ph, **kwargs,
        )

    x, y, w, h = _facade().mini_geometry(False)
    _facade().mini_window = _facade().webview.create_window(
        "Freeda Launcher", html=_facade().mini_orb.ORB_PAGE if split else _facade().mini_orb.PAGE, min_size=(40, 40),
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        js_api=_facade().mini_orb.Api(), x=x, y=y, width=w, height=h, **kwargs,
    )
    # No stackable widgets: `apply()` only ever raises this orb.
    _facade().mini_orb.standalone = True
    _facade().mini_orb.attach(_facade().mini_window, lambda: [], geometry=_facade().mini_geometry, orb_size=_facade().MINI_SIZE)
    if split and _facade().mini_surface_window is not None:
        print("[layout] three-window launcher (FREEDA_MINI_SPLIT)", flush=True)
        _facade().mini_orb.attach_surface(_facade().mini_surface_window, geometry=_facade().mini_geometry)
    if split and _facade().mini_panel_window is not None:
        _facade().mini_orb.attach_panel(_facade().mini_panel_window, geometry=_facade().mini_panel_geometry)
    _facade().mini_orb.on_ask = lambda text: _facade().assistant.ask(text, source="mini")
    _facade().mini_orb.on_app = _facade().open_mini_app
    _facade().mini_orb.on_app_states = _facade().mini_app_states
    _facade().assistant.configure(
        client=_facade()._client, orb_window=lambda: _facade().mini_window, system_prompt=_facade().SYSTEM_PROMPT,
        close_all=_facade()._close_all_soon, relayout=_facade()._relayout_mini,
    )
    threading.Thread(target=lambda: _facade().assistant.Z._kokoro_model(), daemon=True).start()

    def on_mini_loaded() -> None:
        _facade().mini_orb.on_loaded()
        _facade().mini_orb.apply(_facade().mini_orb.mode)

    _facade().mini_window.events.loaded += on_mini_loaded

    if split and _facade().mini_surface_window is not None:
        _facade().mini_surface_window.events.loaded += _facade().mini_orb.on_surface_loaded
    if split and _facade().mini_panel_window is not None:
        _facade().mini_panel_window.events.loaded += _facade().mini_orb.on_panel_loaded

    def _post_start() -> None:
        for _ in range(3):
            time.sleep(0.8)
            _facade().mini_orb.apply(_facade().mini_orb.mode)

    try:
        _facade().webview.start(_post_start, debug=False)
    finally:
        _facade().stop_event.set()


def main() -> None:

    mode = _facade()._wake_mode()
    if mode in ("mini", "orb"):
        # Both orbs run under the one Dock identity, so they share a tile.
        _facade().FREEDA_IDENTITY.adopt(sys.argv[1:])
    # The fan's Freeda marker wears that same face (no-op if it cannot be read).
    face = _facade()._launcher_face_uri()
    _facade().mini_orb.configure_face(face)
    print(f"[layout] fan marker face: {'dock icon' if face else 'drawn glyph'} ({len(face)} chars)",
          flush=True)
    _facade().WINDOW_MODE = mode
    # The first click on a launcher or large-orb window acts instead of only focusing it.
    _facade().mini_orb.enable_first_mouse()
    if mode == "mini":
        _facade()._main_mini()
        return
    if mode == "orb":
        _facade()._main_orb()
        return
    _facade()._main_desktop(mode)


def _main_desktop(mode: str) -> None:
    """Create the windows for `full` (both orbs) or `dashboard` (everything)."""

    dashboard = mode == "dashboard"

    kwargs: Dict[str, Any] = {}
    if _facade().TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = _facade().FALLBACK_BG

    lay = _facade().compute_layout()
    print(f"[layout] screen={_facade().get_screen_area()}", flush=True)
    print("[layout] " + ("dashboard (both orbs + clock/system/Jira/news/recent/workspace)"
                         if dashboard else "both orbs (freeda wake full)"), flush=True)
    for _name, _g in lay.items():
        print(f"[layout] {_name:<7} x={_g[0]} y={_g[1]} w={_g[2]} h={_g[3]}", flush=True)

    def geom(name: str) -> Dict[str, int]:
        x, y, w, h = lay[name]
        return {"x": x, "y": y, "width": w, "height": h}
    if dashboard:
        bar_page = _facade().BAR_PAGE.replace("__LOCALE__", _facade().LOCALE).replace(
            "__HOUR12__", "true" if _facade().HOUR12 else "false"
        )
        jira_page = _facade().JIRA_PAGE.replace("__CSS__", _facade().JIRA_CSS)

        _facade().bar_window = _facade().webview.create_window(
            "Clock & Weather", html=bar_page, min_size=(200, 60),
            frameless=True, easy_drag=False, resizable=False,
            js_api=_facade().BarApi(), **geom("bar"), **kwargs,
        )
        _facade().sys_window = _facade().webview.create_window(
            "System", html=_facade().SYS_PAGE,
            frameless=True, easy_drag=False, resizable=True,
            js_api=_facade().SysApi(), **geom("sys"), **kwargs,
        )
        _facade().jira_window = _facade().webview.create_window(
            "Jira", html=jira_page,
            frameless=True, easy_drag=False, resizable=True,
            js_api=_facade().JiraApi(), **geom("jira"), **kwargs,
        )
        _facade().news_window = _facade().webview.create_window(
            "News", html=_facade().render_news_page([], "Starting...", _facade().active_tab, _facade().active_sub, False),
            frameless=True, easy_drag=False, resizable=True,
            js_api=_facade().NewsApi(), **geom("news"), **kwargs,
        )
        _facade().recent_window = _facade().webview.create_window(
            "Recent Work", html=_facade().recent_work.PAGE,
            frameless=True, easy_drag=False, resizable=True,
            js_api=_facade().recent_work.Api(), **geom("recent"), **kwargs,
        )
        _facade().recent_work.attach(_facade().recent_window, _facade().stop_event, _facade()._close_all_soon)

    _facade().orb_window = _facade().webview.create_window(
        "Freeda", html=_facade().ORB_PAGE,
        frameless=True, easy_drag=False, resizable=False,
        js_api=_facade().OrbApi(), **geom("orb"), **kwargs,
    )
    _facade().mini_window = _facade().webview.create_window(
        "Freeda Launcher", html=_facade().mini_orb.PAGE, min_size=(40, 40),
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        js_api=_facade().mini_orb.Api(), **geom("mini"), **kwargs,
    )
    _facade().workspace_window = None
    if dashboard:
        workspace_api = _facade().workspace.WorkspaceApi()
        workspace_api.set_presenter(_facade()._present_workspace)
        _facade().workspace_window = _facade().webview.create_window(
            "Freeda Workspace", html=_facade().workspace.PAGE, js_api=workspace_api,
            frameless=True, easy_drag=False,
            hidden=True, min_size=(900, 600), on_top=False,
            **geom("workspace"), **kwargs,
        )
        _facade().workspace.attach(_facade().workspace_window, workspace_api)
        _facade().workspace_window.events.loaded += workspace_api.sync_state
        _facade().workspace_window.events.closed += lambda *args: workspace_api.detach()
        _facade().workspace_window.events.closing += _facade()._workspace_closing

    # The launcher orb stacks whatever else is on screen: the whole desktop
    # set on the dashboard, the big orb alone in `full`.
    _facade().mini_orb.standalone = False
    _facade().mini_orb.attach(_facade().mini_window, _facade()._stackable_windows, geometry=_facade().mini_geometry, orb_size=_facade().MINI_SIZE)
    _facade().mini_orb.on_ask = lambda text: _facade().assistant.ask(text, source="mini")
    _facade().mini_orb.on_app = _facade().open_mini_app
    _facade().mini_orb.on_app_states = _facade().mini_app_states
    if dashboard:
        _facade().media_player.configure(screen_area=_facade().get_screen_area, stop_event=_facade().stop_event,
                               window_kwargs=kwargs, dock_anchor=_facade().media_dock_anchor)
        _facade().mini_orb.on_layout = _facade().media_player.relayout_dock
    else:
        _facade().mini_orb.on_layout = None
    _facade().assistant.configure(
        client=_facade()._client, orb_window=lambda: _facade().orb_window, system_prompt=_facade().SYSTEM_PROMPT,
        close_all=_facade()._close_all_soon, relayout=_facade().apply_layout, minimize=_facade()._minimize_orb,
    )
    threading.Thread(target=lambda: _facade().assistant.Z._kokoro_model(), daemon=True).start()

    started = {"bar": False, "sys": False, "jira": False, "news": False}
    placed: set = set()

    def place(name: str, win: Optional[_facade().webview.Window]) -> None:
        if win is None or name in placed:
            return
        placed.add(name)
        x, y, _w, _h = lay[name]
        try:
            win.move(x, y)
        except Exception:  # noqa: BLE001
            pass
        _facade().mini_orb.apply(_facade().mini_orb.mode)

    def on_bar_loaded() -> None:
        place("bar", _facade().bar_window)
        if not started["bar"]:
            started["bar"] = True
            threading.Thread(target=_facade().weather_loop, daemon=True).start()

    def on_sys_loaded() -> None:
        place("sys", _facade().sys_window)
        _facade()._inject_drag(_facade().sys_window)
        if not started["sys"]:
            started["sys"] = True
            threading.Thread(target=_facade().sys_poll_loop, daemon=True).start()

    def on_jira_loaded() -> None:
        place("jira", _facade().jira_window)
        _facade()._inject_drag(_facade().jira_window)
        if not started["jira"]:
            started["jira"] = True
            threading.Thread(target=_facade().jira_poll_loop, daemon=True).start()

    def on_news_loaded() -> None:
        place("news", _facade().news_window)
        _facade()._inject_drag(_facade().news_window)
        if not started["news"]:
            started["news"] = True
            _facade()._news_start_refresh()
            threading.Thread(target=_facade().news_periodic_loop, daemon=True).start()

    def on_recent_loaded() -> None:
        place("recent", _facade().recent_window)
        _facade().recent_work.start()

    def on_orb_loaded() -> None:
        place("orb", _facade().orb_window)

    def on_mini_loaded() -> None:
        place("mini", _facade().mini_window)
        _facade().mini_orb.on_loaded()

    if dashboard:
        _facade().bar_window.events.loaded += on_bar_loaded
        _facade().sys_window.events.loaded += on_sys_loaded
        _facade().jira_window.events.loaded += on_jira_loaded
        _facade().news_window.events.loaded += on_news_loaded
        _facade().recent_window.events.loaded += on_recent_loaded
    _facade().orb_window.events.loaded += on_orb_loaded
    _facade().mini_window.events.loaded += on_mini_loaded

    def _post_start() -> None:
        for _ in range(3):
            time.sleep(0.8)
            _facade().mini_orb.apply(_facade().mini_orb.mode)

    try:
        _facade().webview.start(_post_start, debug=False)
    finally:
        _facade().stop_event.set()

