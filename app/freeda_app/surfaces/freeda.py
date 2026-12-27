"""Freeda — orb + clock/weather + system + jira + news, combined launcher.

Six frameless, always-on-top pywebview windows (Recent Work sits under News):

  * Clock & Weather — slim translucent bar pinned to the top-right.
  * System          — glass metrics panel directly below the weather bar.
  * Jira            — in-progress issues dashboard below the System panel.
  * News            — RSS reader with Local / International / Favourites / Saved
                      tabs and a local Qwen summariser, left of the orb.
  * Recent Work     — most recently modified files, under News.
  * Freeda orb      — glowing AI orb centred on the primary screen.

A small launcher orb sits in the bottom-right corner (20% larger than before),
raising and lowering every other window as needed. All windows are draggable
and share the same glass theme.

Which windows start depends on the launch arguments (`_wake_mode`):

  * (none)      the big orb alone
  * mini        the launcher orb alone
  * full        both orbs
  * dashboard   everything above

`freeda wake [mini|full|dashboard]` sets these.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple
import pyttsx3
from datetime import datetime

import requests

import psutil
import webview
from dotenv import load_dotenv

load_dotenv()

from freeda_app.runtime import prompts  # noqa: E402
from freeda_app.runtime import cache  # noqa: E402
from freeda_app.integrations import jira_client  # noqa: E402
from freeda_app.surfaces import recent_work  # noqa: E402
from freeda_app.surfaces import mini_orb  # noqa: E402
from freeda_app.shared import macos_app  # noqa: E402
from freeda_app.surfaces import media_player  # noqa: E402
from freeda_app.surfaces import orb_widget
from freeda_app.runtime import assistant  # noqa: E402
from freeda_app.surfaces import workspace  # noqa: E402
from freeda_app.runtime.local_qwen_client import APIError, LocalLMClient  # noqa: E402
from freeda_core import sysinfo as _sysinfo  # noqa: E402
from freeda_app.paths import assets_dir, repo_root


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

from freeda_app.surfaces.freeda_widget_data import (
    _save_news_saved,
    _is_thinking_leak,
    _news_item_html,
    render_news_page,
    _read_top_processes,
    _jira_build_jql,
    _jira_filter_primary,
    _jira_sort_priority,
    _jira_base_url,
    _jira_adf_to_text,
    _jira_clean_text,
    _jira_fetch_details,
    _parse_weather,
    fetch_weather,
    _strip_html,
    fetch_feed,
    summarize_news,
    _news_default_feeds,
    _news_fetch_and_summarize,
)  # init-time uses; PEP 562 handles the rest


# One macOS Dock identity for both orbs (decision 0076): the launcher and the
# big orb adopt the same bundle, so the Dock holds a single Freeda tile with the
# Freeda face instead of the launcher's face beside the big orb's generic Python
# rocket. `mini-icon.png` is the built icon; the avatar is the committed one.
FREEDA_IDENTITY = macos_app.Identity(
    name="Freeda",
    bundle_id="ai.freeda.mini",
    icons=("mini-icon.png", "freeda-avatar.jpg"),
    script=__file__,
)

# ---------------------------------------------------------------------------
# Shared config
# ---------------------------------------------------------------------------
TRANSPARENT = True
FALLBACK_BG = "#05070d"
SCREEN_MARGIN = 14

SYSTEM_PROMPT = prompts.get("assistant.desktop")

NEWS_SYSTEM_PROMPT = prompts.get("widget.news.terse")

# Clock & weather ----------------------------------------------------------
BAR_WIDTH = 560
BAR_HEIGHT = 92

LOCATION_NAME = "Nairobi"
LATITUDE = -1.2921
LONGITUDE = 36.8219
UNITS = "celsius"
WEATHER_REFRESH_SECONDS = 15 * 60
LOCALE = "en-US"
HOUR12 = True

# System widget ------------------------------------------------------------
SYS_WIDTH = 380
SYS_HEIGHT = 340
SYS_GAP = 10
SYS_TICK = 1.0
SYS_HISTORY = 60

# Jira widget --------------------------------------------------------------
JIRA_WIDTH = 380
JIRA_HEIGHT = 400
JIRA_GAP = 10
JIRA_POLL_SECONDS = 600
JIRA_MAX_ISSUES = 50
JIRA_BOARD_ID = int(os.environ.get("JIRA_BOARD_ID", "1"))

JIRA_REQUIRED_CLAUSES = (
    "assignee = currentUser() "
    "AND statusCategory = 'In Progress' "
    "AND sprint in openSprints()"
)
JIRA_DEFAULT_ORDER = "ORDER BY priority DESC, updated DESC"
JIRA_PRIMARY_TYPES = {"epic", "story", "task", "bug", "spike", "initiative"}
JIRA_PRIORITY_RANK = {
    "blocker": 0, "highest": 0, "critical": 0,
    "high": 1, "major": 1,
    "medium": 2,
    "low": 3, "minor": 3,
    "lowest": 4, "trivial": 4,
}

# News widget --------------------------------------------------------------
NEWS_WIDTH = 480
NEWS_HEIGHT = 740
NEWS_GAP = 14
NEWS_REFRESH_SECONDS = 30 * 60
NEWS_MAX_PER_CATEGORY = 6
NEWS_SUMMARY_MAX_CHARS = 240
NEWS_SAVED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved.json")
NEWS_USER_AGENT = "Mozilla/5.0 (Macintosh) NewsWidget/1.0"

LOCAL_FEEDS = [
    ("Headlines",   "https://www.standardmedia.co.ke/rss/headlines.php"),
    ("Kenya",       "https://www.standardmedia.co.ke/rss/kenya.php"),
    ("World",       "https://www.standardmedia.co.ke/rss/world.php"),
    ("Politics",    "https://www.standardmedia.co.ke/rss/politics.php"),
    ("Business",    "https://www.standardmedia.co.ke/rss/business.php"),
    ("Sports",      "https://www.standardmedia.co.ke/rss/sports.php"),
    ("Opinion",     "https://www.standardmedia.co.ke/rss/opinion.php"),
    ("Entertainment", "https://www.standardmedia.co.ke/rss/entertainment.php"),
]

INTL_BBC_FEEDS = [
    ("World",       "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("UK",          "https://feeds.bbci.co.uk/news/uk/rss.xml"),
    ("Business",    "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("Politics",    "https://feeds.bbci.co.uk/news/politics/rss.xml"),
    ("Technology",  "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("Science",     "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
    ("Health",      "https://feeds.bbci.co.uk/news/health/rss.xml"),
    ("Entertainment", "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml"),
]

FAV_TECHCRUNCH = ("TechCrunch", "https://techcrunch.com/feed/")

# Orb ----------------------------------------------------------------------
# Roomier orb window: 440x700 clustered the radial mode fan (decision 0087);
# a wider window lets the fan breathe. _facade().compute_layout still clamps the width to
# the available centre column and the height to the screen, so small displays
# shrink it.
ORB_WIDTH = 560
ORB_HEIGHT = 820

# ---------------------------------------------------------------------------
# Singletons
# ---------------------------------------------------------------------------
try:
    _client: Optional[LocalLMClient] = LocalLMClient()
except Exception:  # noqa: BLE001
    traceback.print_exc()
    _client = None

CACHE = cache.load()
_bad_keys = [k for k, v in CACHE.items()
             if v.lstrip().lower().startswith(("thinking process", "<think>")) or len(v) > 600]
for _k in _bad_keys:
    del CACHE[_k]
if _bad_keys:
    cache.save(CACHE)

NEWS_SAVED: List[Dict[str, str]] = []
if os.path.exists(NEWS_SAVED_PATH):
    try:
        with open(NEWS_SAVED_PATH) as f:
            d = json.load(f)
            if isinstance(d, list):
                NEWS_SAVED = d
    except (OSError, json.JSONDecodeError):
        pass






# ===========================================================================
# CLOCK & WEATHER — page
# ===========================================================================
BAR_PAGE = (assets_dir() / "freeda_bar.html").read_text(encoding="utf-8")


# ===========================================================================
# SYSTEM — page
# ===========================================================================
SYS_PAGE = (assets_dir() / "freeda_sys.html").read_text(encoding="utf-8")


# ===========================================================================
# JIRA — page
# ===========================================================================
JIRA_CSS = (assets_dir() / "freeda_jira.css").read_text(encoding="utf-8")

JIRA_PAGE = (assets_dir() / "freeda_jira.html").read_text(encoding="utf-8")


# ===========================================================================
# NEWS — page
# ===========================================================================
NEWS_CSS = (assets_dir() / "freeda_news.css").read_text(encoding="utf-8")

NEWS_RIBBON_SVG = (
    '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M6 3h12a1 1 0 0 1 1 1v17l-7-4-7 4V4a1 1 0 0 1 1-1z"/>'
    '</svg>'
)
NEWS_TRASH_SVG = (
    '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M6 7l1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13"/>'
    '</svg>'
)






# ===========================================================================
# FREEDA ORB — page
# ===========================================================================
ORB_PAGE = orb_widget.ORB_PAGE
# ===========================================================================
# System collectors — shared with the system_diagnostics tool
#
# The readers and machine constants live in freeda_core.sysinfo so the panel and
# the model read the same figures. They keep their historical private names here
# because _facade().sys_poll_loop() calls them.
# ===========================================================================
_fmt_uptime = _sysinfo.fmt_uptime
CHIP = _sysinfo.CHIP
HOST = _sysinfo.HOST
GROUPS = _sysinfo.GROUPS
_read_pressure = _sysinfo.read_pressure
_read_compressed_bytes = _sysinfo.read_compressed_bytes
_read_gpu = _sysinfo.read_gpu
_read_thermal = _sysinfo.read_thermal
_read_battery = _sysinfo.read_battery
_read_fan = _sysinfo.read_fan
_read_disk_usage = _sysinfo.read_disk_usage




# ===========================================================================
# Jira collectors
# ===========================================================================


JIRA_JQL = _jira_build_jql(os.environ.get("JIRA_JQL", ""))






_JIRA_BASE_URL_ENV = ("JIRA_BASE_URL", "JIRA_URL", "JIRA_SERVER", "JIRA_HOST", "JIRA_DOMAIN", "JIRA_SITE")
_JIRA_BASE_URL_ATTR = ("BASE_URL", "JIRA_BASE_URL", "JIRA_URL", "JIRA_SERVER", "JIRA_HOST", "JIRA_DOMAIN")
_JIRA_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*-\d+")
_JIRA_MAX_TEXT = 20000










# ===========================================================================
# Weather + News collectors
# ===========================================================================














# ===========================================================================
# APIs
# ===========================================================================
bar_window: Optional[webview.Window] = None
sys_window: Optional[webview.Window] = None
jira_window: Optional[webview.Window] = None
news_window: Optional[webview.Window] = None
orb_window: Optional[webview.Window] = None
recent_window: Optional[webview.Window] = None
mini_window: Optional[webview.Window] = None
# The fan and prompt-box windows when the launcher runs as several windows
# (decisions 0075 and 0078); None on the single-window path.
mini_surface_window: Optional[webview.Window] = None
mini_panel_window: Optional[webview.Window] = None
workspace_window: Optional[webview.Window] = None
workspace_open = False
workspace_destroying = False
# Which windows `freeda.py` opened: "orb", "mini", "full", or "dashboard"
# (see `_facade()._wake_mode`). Read by `_facade()._stackable_windows`.
WINDOW_MODE = "orb"
stop_event = threading.Event()
weather_refresh_event = threading.Event()
jira_refresh_event = threading.Event()
news_refresh_event = threading.Event()

# News state
active_tab = "local"
active_sub = LOCAL_FEEDS[0][0]
news_busy_lock = threading.Lock()
news_busy = False
news_items_cache: List[Dict[str, str]] = []
news_status_cache = "Starting…"
news_items_by_link: Dict[str, Dict[str, str]] = {}












class BarApi:
    def refresh_weather(self) -> None:
        weather_refresh_event.set()
    def toggle_workspace(self) -> None:
        _facade()._toggle_workspace()
    def close_all(self) -> None:
        _facade()._close_all_soon()


class SysApi:
    def close_all(self) -> None:
        _facade()._close_all_soon()


class JiraApi:
    def get_details(self, key: str) -> Dict[str, Any]:
        try:
            return _facade()._jira_fetch_details(key)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    def refresh(self) -> None:
        jira_refresh_event.set()

    def close_all(self) -> None:
        _facade()._close_all_soon()


class NewsApi:
    def open_link(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def refresh(self) -> None:
        _facade()._news_start_refresh()

    def set_tab(self, tab: str) -> None:
        global active_tab, active_sub
        if tab not in ("local", "international", "favourites", "saved"):
            return
        active_tab = tab
        if tab == "local":
            active_sub = LOCAL_FEEDS[0][0]
        elif tab == "international":
            active_sub = INTL_BBC_FEEDS[0][0]
        elif tab == "favourites":
            active_sub = "TechCrunch"
        elif tab == "saved":
            active_sub = ""
        _facade()._news_start_refresh()

    def set_sub(self, sub: str) -> None:
        global active_sub
        valid = False
        if active_tab == "local":
            valid = sub in [n for n, _ in LOCAL_FEEDS]
        elif active_tab == "international":
            valid = sub in [n for n, _ in INTL_BBC_FEEDS]
        elif active_tab == "favourites":
            valid = (sub == "TechCrunch")
        if valid:
            active_sub = sub
            _facade()._news_start_refresh()

    def toggle_save(self, url: str) -> None:
        global NEWS_SAVED
        existing = next((s for s in NEWS_SAVED if s.get("link") == url), None)
        if existing:
            NEWS_SAVED = [s for s in NEWS_SAVED if s.get("link") != url]
        else:
            item = news_items_by_link.get(url)
            if item:
                NEWS_SAVED.append({
                    "title": item.get("title", ""), "link": url,
                    "summary": item.get("summary", ""), "source": item.get("source", ""),
                })
        _facade()._save_news_saved()
        _facade()._news_render(news_items_cache, news_status_cache)

    def delete_saved(self, url: str) -> None:
        global NEWS_SAVED
        before = len(NEWS_SAVED)
        NEWS_SAVED = [s for s in NEWS_SAVED if s.get("link") != url]
        if len(NEWS_SAVED) != before:
            _facade()._save_news_saved()
            _facade()._news_render(news_items_cache, news_status_cache)

    def clear_saved(self) -> None:
        global NEWS_SAVED
        NEWS_SAVED = []
        _facade()._save_news_saved()
        _facade()._news_render(news_items_cache, news_status_cache)

    def close_all(self) -> None:
        _facade()._close_all_soon()


# The big orb's JS bridge lives in assistant.py: it routes a request by the Brain/Work modes,
# drives both orbs' states and the voice, and serves the launcher orb's input too.
OrbApi = assistant.OrbApi


# ===========================================================================
# Background loops
# ===========================================================================














# ===========================================================================
# Layout
# ===========================================================================
LAYOUT_GAP = 10
SIDE_FRACTION = 0.28
SIDE_MIN = 400
SIDE_MAX = 460
BAR_PAD = 10
NEWS_FRACTION = 0.58
RECENT_MIN = 280
SYS_MIN = 300

# Launcher orb sizing. 84 px base × 1.20 = ~101 px window, ~67 px visible sphere.
MINI_SIZE = 131     # 30% increase from 101
MINI_GLOW = 22      # 30% increase from 17
MINI_PANEL_W = 360  # reasoning card + quick input, left of the clear space
MINI_PANEL_GAP = 150  # clear space keeping the card off the orb and its app fan
MINI_PANEL_H = 194
MINI_RADIAL_SIZE = 380


















DRAG_JS = (
    "(function(){var h=document.getElementById('head');"
    "if(!h||h.dataset.drag)return;h.dataset.drag='1';"
    "var t=h.firstElementChild;if(!t)return;"
    "t.classList.add('pywebview-drag-region');t.style.flex='1';t.style.alignSelf='stretch';"
    "var s=document.createElement('style');"
    "s.textContent='.pywebview-drag-region *{pointer-events:none}';"
    "document.head.appendChild(s);})();"
)












# ===========================================================================
# Launcher fan apps
# ===========================================================================
# The apps the launcher orb's fan can open: the scripts beside this file, run
# with the launcher's own interpreter from the project root so they pick up the
# venv the rest of the app uses. Each gets its own session, so it stays its own
# app (the same launch shape as the `freeda` CLI).
MINI_APP_SCRIPTS: Dict[str, str] = {
    "terminal": "terminal.py",
    "radio": "radio_player.py",
    "music": "music_player.py",
    "video": "video_player.py",
    # The movie player is the video player in its catalogue mode, so the two are
    # told apart by the flag the icon passes (the same one `freeda movie` uses).
    "movie": "video_player.py",
    "workspace": "workspace-improved.py",
    "ide": "ide.py",
    "github": "github.py",
}
# Extra arguments an icon passes to its script (none for most of them).
MINI_APP_ARGS: Dict[str, List[str]] = {"movie": ["--movies"]}
# The fan's Freeda marker is the big orb, which is `freeda.py` itself. It is not
# in MINI_APP_SCRIPTS, because it shares its script with this launcher: an orb is
# a `freeda.py` that is *not* running as another launcher (decision 0076). The
# other wake modes (`--full`, `--dashboard`) already contain the big orb, so
# clicking the marker raises them rather than opening a second orb.
ORB_APP = "orb"
_ORB_SCRIPT = "freeda.py"
_ORB_NOT_ORB_FLAGS = ("--mini",)

_MINI_APP_ROOT = os.path.dirname(os.path.abspath(__file__))
_mini_apps_lock = threading.RLock()




































if __name__ == "__main__":
    _facade().main()

# Re-exported lazily (PEP 562): the leaf reaches constants, caches and state
# back here — top-level imports would circularly break a direct leaf import.
_LEAF_NAMES = {'_is_thinking_leak': 'freeda_app.surfaces.freeda_widget_data', '_jira_adf_to_text': 'freeda_app.surfaces.freeda_widget_data', '_jira_base_url': 'freeda_app.surfaces.freeda_widget_data', '_jira_build_jql': 'freeda_app.surfaces.freeda_widget_data', '_jira_clean_text': 'freeda_app.surfaces.freeda_widget_data', '_jira_fetch_details': 'freeda_app.surfaces.freeda_widget_data', '_jira_filter_primary': 'freeda_app.surfaces.freeda_widget_data', '_jira_sort_priority': 'freeda_app.surfaces.freeda_widget_data', '_news_default_feeds': 'freeda_app.surfaces.freeda_widget_data', '_news_fetch_and_summarize': 'freeda_app.surfaces.freeda_widget_data', '_news_item_html': 'freeda_app.surfaces.freeda_widget_data', '_parse_weather': 'freeda_app.surfaces.freeda_widget_data', '_read_top_processes': 'freeda_app.surfaces.freeda_widget_data', '_save_news_saved': 'freeda_app.surfaces.freeda_widget_data', '_strip_html': 'freeda_app.surfaces.freeda_widget_data', 'fetch_feed': 'freeda_app.surfaces.freeda_widget_data', 'fetch_weather': 'freeda_app.surfaces.freeda_widget_data', 'render_news_page': 'freeda_app.surfaces.freeda_widget_data', 'summarize_news': 'freeda_app.surfaces.freeda_widget_data',
    '_close_all': 'freeda_app.surfaces.freeda_widget_loops', '_close_all_soon': 'freeda_app.surfaces.freeda_widget_loops', '_news_fetch_worker': 'freeda_app.surfaces.freeda_widget_loops', '_news_render': 'freeda_app.surfaces.freeda_widget_loops', '_news_start_refresh': 'freeda_app.surfaces.freeda_widget_loops', '_present_workspace': 'freeda_app.surfaces.freeda_widget_loops', '_toggle_workspace': 'freeda_app.surfaces.freeda_widget_loops', '_workspace_closing': 'freeda_app.surfaces.freeda_widget_loops', 'jira_poll_loop': 'freeda_app.surfaces.freeda_widget_loops', 'news_periodic_loop': 'freeda_app.surfaces.freeda_widget_loops', 'sys_poll_loop': 'freeda_app.surfaces.freeda_widget_loops', 'weather_loop': 'freeda_app.surfaces.freeda_widget_loops',
    '_clamp': 'freeda_app.surfaces.freeda_layout', '_inject_drag': 'freeda_app.surfaces.freeda_layout', '_stackable_windows': 'freeda_app.surfaces.freeda_layout', 'apply_layout': 'freeda_app.surfaces.freeda_layout', 'compute_layout': 'freeda_app.surfaces.freeda_layout', 'get_screen_area': 'freeda_app.surfaces.freeda_layout', 'media_dock_anchor': 'freeda_app.surfaces.freeda_layout', 'mini_geometry': 'freeda_app.surfaces.freeda_layout', 'mini_panel_geometry': 'freeda_app.surfaces.freeda_layout',
    '_app_state': 'freeda_app.surfaces.freeda_mini_apps', '_frontmost_pid': 'freeda_app.surfaces.freeda_mini_apps', '_launcher_face_uri': 'freeda_app.surfaces.freeda_mini_apps', '_mini_app_pids': 'freeda_app.surfaces.freeda_mini_apps', '_mini_app_pids_map': 'freeda_app.surfaces.freeda_mini_apps', '_mini_split_enabled': 'freeda_app.surfaces.freeda_mini_apps', '_minimize_orb': 'freeda_app.surfaces.freeda_mini_apps', '_orb_pids': 'freeda_app.surfaces.freeda_mini_apps', '_owned_app_window': 'freeda_app.surfaces.freeda_mini_apps', '_present_orb': 'freeda_app.surfaces.freeda_mini_apps', '_raise_mini_app': 'freeda_app.surfaces.freeda_mini_apps', '_relayout_mini': 'freeda_app.surfaces.freeda_mini_apps', '_relayout_orb': 'freeda_app.surfaces.freeda_mini_apps', '_start_mini_app': 'freeda_app.surfaces.freeda_mini_apps', '_wake_mode': 'freeda_app.surfaces.freeda_mini_apps', '_window_in_front': 'freeda_app.surfaces.freeda_mini_apps', 'mini_app_states': 'freeda_app.surfaces.freeda_mini_apps', 'open_mini_app': 'freeda_app.surfaces.freeda_mini_apps',
    '_main_desktop': 'freeda_app.surfaces.freeda_mains', '_main_mini': 'freeda_app.surfaces.freeda_mains', '_main_orb': 'freeda_app.surfaces.freeda_mains', 'main': 'freeda_app.surfaces.freeda_mains'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

