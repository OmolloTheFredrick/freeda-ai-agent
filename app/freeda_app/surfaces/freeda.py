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
from freeda_app.paths import repo_root

# One macOS Dock identity for both orbs (decision 0076): the launcher and the
# big orb adopt the same bundle, so the Dock holds a single Freeda tile with the
# Freeda face instead of the launcher's face beside the big orb's generic Python
# rocket. `mini-icon.png` is the built icon; the avatar is the committed one.
FREEDA_IDENTITY = macos_app.Identity(
    name="Freeda",
    bundle_id="ai.freeda.mini",
    icons=("mini-icon.png", "freeda-avatar.png"),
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
# a wider window lets the fan breathe. compute_layout still clamps the width to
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


def _save_news_saved() -> None:
    try:
        with open(NEWS_SAVED_PATH, "w") as f:
            json.dump(NEWS_SAVED, f, indent=2)
    except OSError:
        pass


def _is_thinking_leak(value: str) -> bool:
    return value.lstrip().lower().startswith(("thinking process", "<think>"))


# ===========================================================================
# CLOCK & WEATHER — page
# ===========================================================================
BAR_PAGE = (repo_root() / "assets" / "freeda_bar.html").read_text(encoding="utf-8")


# ===========================================================================
# SYSTEM — page
# ===========================================================================
SYS_PAGE = (repo_root() / "assets" / "freeda_sys.html").read_text(encoding="utf-8")


# ===========================================================================
# JIRA — page
# ===========================================================================
JIRA_CSS = (repo_root() / "assets" / "freeda_jira.css").read_text(encoding="utf-8")

JIRA_PAGE = (repo_root() / "assets" / "freeda_jira.html").read_text(encoding="utf-8")


# ===========================================================================
# NEWS — page
# ===========================================================================
NEWS_CSS = (repo_root() / "assets" / "freeda_news.css").read_text(encoding="utf-8")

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


def _news_item_html(i: int, article: Dict[str, str], is_saved: bool, on_saved_tab: bool) -> str:
    title = html.escape(article.get("title", ""))
    summary = html.escape(article.get("summary", "")).replace("\n", "<br>")
    source = html.escape(article.get("source", ""))
    safe_link = json.dumps(article.get("link", ""))

    ribbon_cls = "actbtn save on" if is_saved else "actbtn save"
    ribbon_btn = (
        f'<button class="{ribbon_cls}" title="{"Unsave" if is_saved else "Save"}" '
        f'onclick=\'toggleSave({safe_link}); return false;\'>{NEWS_RIBBON_SVG}</button>'
    )
    trash_btn = (
        f'<button class="actbtn del" title="Delete" '
        f'onclick=\'deleteSaved({safe_link}); return false;\'>{NEWS_TRASH_SVG}</button>'
        if on_saved_tab else ""
    )
    return (
        '<div class="item">'
        '<div class="row1">'
        f'<span class="idx">{i}</span>'
        f'<a class="title" href="#" onclick=\'openLink({safe_link}); return false;\'>{title}</a>'
        f'<span class="actions">{ribbon_btn}{trash_btn}</span>'
        '</div>'
        f'<div class="summary">{summary}</div>'
        f'<div class="src">{source}</div>'
        '</div>'
    )


def render_news_page(items: List[Dict[str, str]], status: str,
                     active_tab: str, active_sub: str, busy_now: bool) -> str:
    saved_links = {s.get("link") for s in NEWS_SAVED}
    on_saved_tab = (active_tab == "saved")

    rows = []
    if not items:
        rows.append('<div class="empty">Nothing here yet.</div>')
    else:
        for i, a in enumerate(items, 1):
            rows.append(_news_item_html(i, a, a.get("link") in saved_links, on_saved_tab))

    tabs_html = ""
    for t in ("local", "international", "favourites", "saved"):
        cls = "tab on" if t == active_tab else "tab"
        tabs_html += f'<button class="{cls}" onclick="setTab(\'{t}\')">{t.capitalize()}</button>'

    subs_html = ""
    subs_visible = True
    if active_tab == "local":
        for name, _url in LOCAL_FEEDS:
            cls = "subtab on" if name == active_sub else "subtab"
            subs_html += f'<button class="{cls}" onclick="setSub(\'{name}\')">{name}</button>'
    elif active_tab == "international":
        for name, _url in INTL_BBC_FEEDS:
            cls = "subtab on" if name == active_sub else "subtab"
            subs_html += f'<button class="{cls}" onclick="setSub(\'{name}\')">{name}</button>'
    elif active_tab == "favourites":
        cls = "subtab on" if active_sub == "TechCrunch" else "subtab"
        subs_html += f'<button class="{cls}" onclick="setSub(\'TechCrunch\')">TechCrunch</button>'
    elif active_tab == "saved":
        subs_visible = False

    subtabs_attr = "" if subs_visible else " hidden"
    btn_attrs = " disabled" if busy_now else ""
    clear_attrs = "" if (on_saved_tab and items) else " hidden"

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>{NEWS_CSS}</style></head>
<body>
<div id="wrap">
  <div id="head">
    <div style="flex:1">
      <h1>News / Local AI</h1>
      <div id="sub">Summarized locally by Qwen</div>
    </div>
    <div class="btns">
      <button id="clearall" class="iconbtn" onclick="doClearAll()"{clear_attrs} title="Clear all saved">Clear all</button>
      <button id="refresh" class="iconbtn" onclick="doRefresh()"{btn_attrs} title="Refresh"><span id="ricon">↻</span></button>
      <button class="iconbtn" onclick="doClose()" title="Close">✕</button>
    </div>
  </div>
  <div id="tabs">{tabs_html}</div>
  <div id="subtabs"{subtabs_attr}>{subs_html}</div>
  <div id="status-bar"><div class="grow" id="status">{html.escape(status)}</div></div>
  <div id="feed">{''.join(rows)}</div>
</div>
<script>
function openLink(url) {{ pywebview.api.open_link(url); }}
function doRefresh() {{ pywebview.api.refresh(); }}
function doClose()   {{ pywebview.api.close_all(); }}
function doClearAll() {{ pywebview.api.clear_saved(); }}
function setTab(t)   {{ pywebview.api.set_tab(t); }}
function setSub(s)   {{ pywebview.api.set_sub(s); }}
function toggleSave(url) {{ pywebview.api.toggle_save(url); }}
function deleteSaved(url) {{ pywebview.api.delete_saved(url); }}
</script>
</body></html>"""


# ===========================================================================
# FREEDA ORB — page
# ===========================================================================
ORB_PAGE = orb_widget.ORB_PAGE
# ===========================================================================
# System collectors — shared with the system_diagnostics tool
#
# The readers and machine constants live in freeda_core.sysinfo so the panel and
# the model read the same figures. They keep their historical private names here
# because sys_poll_loop() calls them.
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


def _read_top_processes(n: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    """The panel shows four rows per ranking; the tool picks its own count."""
    return _sysinfo.read_top_processes(n)


# ===========================================================================
# Jira collectors
# ===========================================================================
def _jira_build_jql(user_jql: str) -> str:
    parts = re.split(r"\border\s+by\b", user_jql or "", maxsplit=1, flags=re.IGNORECASE)
    extra = parts[0].strip()
    order = f"ORDER BY {parts[1].strip()}" if len(parts) > 1 and parts[1].strip() else JIRA_DEFAULT_ORDER
    where = JIRA_REQUIRED_CLAUSES + (f" AND ({extra})" if extra else "")
    return f"{where} {order}"


JIRA_JQL = _jira_build_jql(os.environ.get("JIRA_JQL", ""))


def _jira_filter_primary(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    primary = [i for i in issues if (i.get("type") or "").strip().lower() in JIRA_PRIMARY_TYPES]
    return primary if primary else issues


def _jira_sort_priority(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def rank(i: Dict[str, Any]) -> int:
        return JIRA_PRIORITY_RANK.get((i.get("priority") or "").strip().lower(), 5)
    return sorted(issues, key=rank)


_JIRA_BASE_URL_ENV = ("JIRA_BASE_URL", "JIRA_URL", "JIRA_SERVER", "JIRA_HOST", "JIRA_DOMAIN", "JIRA_SITE")
_JIRA_BASE_URL_ATTR = ("BASE_URL", "JIRA_BASE_URL", "JIRA_URL", "JIRA_SERVER", "JIRA_HOST", "JIRA_DOMAIN")
_JIRA_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*-\d+")
_JIRA_MAX_TEXT = 20000


def _jira_base_url() -> str:
    value = ""
    for name in _JIRA_BASE_URL_ENV:
        value = os.environ.get(name, "").strip()
        if value:
            break
    if not value:
        for attr in _JIRA_BASE_URL_ATTR:
            candidate = getattr(jira_client, attr, "")
            if isinstance(candidate, str) and candidate.strip():
                value = candidate.strip()
                break
    if not value:
        raise RuntimeError(
            "Jira site URL not found. Set JIRA_BASE_URL "
            "(e.g. https://yourcompany.atlassian.net) in your .env file."
        )
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    return value.rstrip("/")


def _jira_adf_to_text(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(_jira_adf_to_text(n) for n in node)
    if not isinstance(node, dict):
        return ""
    kind = node.get("type")
    attrs = node.get("attrs") or {}
    content = node.get("content") or []
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    if kind == "mention":
        return attrs.get("text") or "@someone"
    if kind == "emoji":
        return attrs.get("text") or attrs.get("shortName", "")
    if kind in ("inlineCard", "blockCard", "embedCard"):
        return attrs.get("url", "")
    if kind == "rule":
        return "\n---\n\n"
    if kind in ("media", "mediaSingle", "mediaGroup", "mediaInline"):
        return "[attachment]\n"
    if kind in ("bulletList", "orderedList"):
        lines = []
        for i, item in enumerate(content, 1):
            prefix = "• " if kind == "bulletList" else f"{i}. "
            body = _jira_adf_to_text(item).strip().replace("\n", "\n   ")
            lines.append(prefix + body)
        return "\n".join(lines) + "\n\n"
    if kind == "codeBlock":
        return _jira_adf_to_text(content).strip("\n") + "\n\n"
    if kind == "table":
        return "".join(_jira_adf_to_text(row) for row in content) + "\n"
    if kind == "tableRow":
        cells = [_jira_adf_to_text(c).strip().replace("\n", " ") for c in content]
        return " | ".join(cells) + "\n"
    if kind in ("paragraph", "heading"):
        return _jira_adf_to_text(content) + "\n\n"
    if kind == "blockquote":
        quoted = _jira_adf_to_text(content).strip().replace("\n", "\n> ")
        return "> " + quoted + "\n\n"
    return _jira_adf_to_text(content)


def _jira_clean_text(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > _JIRA_MAX_TEXT:
        text = text[:_JIRA_MAX_TEXT].rstrip() + "\n… (truncated)"
    return text


def _jira_fetch_details(key: str) -> Dict[str, Any]:
    if not _JIRA_KEY_RE.fullmatch(key or ""):
        raise ValueError(f"Invalid issue key: {key!r}")
    email = os.environ.get("JIRA_EMAIL", "")
    token = os.environ.get("JIRA_TOKEN", "")
    if not email or not token:
        raise PermissionError("JIRA_EMAIL / JIRA_TOKEN are not set")
    url = f"{_jira_base_url()}/rest/api/3/issue/{key}?fields=description,comment"
    auth = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        url, headers={"Authorization": f"Basic {auth}", "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionError(f"HTTP {exc.code} from Jira") from exc
        raise RuntimeError(f"Jira returned HTTP {exc.code} for {key}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not reach Jira: {exc}") from exc
    fields = data.get("fields") or {}
    comments = (fields.get("comment") or {}).get("comments") or []
    last = max(comments, key=lambda c: c.get("created", "")) if comments else None
    return {
        "description": _jira_clean_text(_jira_adf_to_text(fields.get("description"))),
        "comment": (
            {
                "author": (last.get("author") or {}).get("displayName", "Unknown"),
                "created": last.get("created", ""),
                "body": _jira_clean_text(_jira_adf_to_text(last.get("body"))),
            }
            if last else None
        ),
        "error": None,
    }


# ===========================================================================
# Weather + News collectors
# ===========================================================================
def _parse_weather(data: Dict[str, Any]) -> Dict[str, Any]:
    cur = data["current"]
    daily = data.get("daily") or {}
    highs = daily.get("temperature_2m_max") or [None]
    lows = daily.get("temperature_2m_min") or [None]
    return {
        "ok": True,
        "temp": round(cur["temperature_2m"]),
        "code": int(cur["weather_code"]),
        "is_day": bool(cur.get("is_day", 1)),
        "high": None if highs[0] is None else round(highs[0]),
        "low": None if lows[0] is None else round(lows[0]),
        "loc": LOCATION_NAME,
        "updated": time.strftime("%H:%M"),
    }


def fetch_weather() -> Dict[str, Any]:
    query = urllib.parse.urlencode({
        "latitude": LATITUDE, "longitude": LONGITUDE,
        "current": "temperature_2m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "temperature_unit": UNITS, "timezone": "auto", "forecast_days": 1,
    })
    request = urllib.request.Request(
        f"https://api.open-meteo.com/v1/forecast?{query}",
        headers={"Accept": "application/json", "User-Agent": "freeda-widget"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        return _parse_weather(data)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def fetch_feed(url: str, limit: int = NEWS_MAX_PER_CATEGORY) -> List[Dict[str, str]]:
    req = urllib.request.Request(url, headers={"User-Agent": NEWS_USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    items: List[Dict[str, str]] = []
    for item in root.findall(".//item")[:limit]:
        title = _strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        desc = _strip_html(item.findtext("description") or "")
        if title and link:
            items.append({"title": title, "link": link, "summary": desc})
    return items


def summarize_news(title: str, excerpt: str, link: str) -> str:
    cached = CACHE.get(link)
    if cached and not cached.startswith("("):
        return cached
    messages = [
        {"role": "system", "content": NEWS_SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"Title: {title}\nExcerpt: {excerpt}\n\nTwo-sentence summary:"
        )},
    ]
    if _client is None:
        return excerpt[:NEWS_SUMMARY_MAX_CHARS] or "(no summary)"
    try:
        chat = getattr(_client, "chat_no_think", None) or _client.chat
        result = chat(messages)
        choice = result["choices"][0]
        text = (choice["message"].get("content") or "").strip()
        if not text or _is_thinking_leak(text):
            return excerpt[:NEWS_SUMMARY_MAX_CHARS] or "(no summary)"
    except (APIError, KeyError, IndexError, TypeError) as exc:
        return f"(Qwen unavailable: {exc})"
    if not text.startswith("("):
        CACHE[link] = text
        cache.save(CACHE)
    return text


def _news_default_feeds(tab: str, sub: str) -> List[Tuple[str, str]]:
    if tab == "local":
        for name, url in LOCAL_FEEDS:
            if name == sub:
                return [(f"Standard · {name}", url)]
        return [("Standard · Headlines", LOCAL_FEEDS[0][1])]
    if tab == "international":
        for name, url in INTL_BBC_FEEDS:
            if name == sub:
                return [(f"BBC · {name}", url)]
        return [("BBC · World", INTL_BBC_FEEDS[0][1])]
    if tab == "favourites":
        if sub == "TechCrunch":
            return [("TechCrunch", FAV_TECHCRUNCH[1])]
        return []
    return []


def _news_fetch_and_summarize(tab: str, sub: str) -> List[Dict[str, str]]:
    if tab == "saved":
        return list(NEWS_SAVED)
    if tab == "favourites" and sub != "TechCrunch":
        return []
    results: List[Dict[str, str]] = []
    for source_label, url in _news_default_feeds(tab, sub):
        try:
            raw_items = fetch_feed(url, NEWS_MAX_PER_CATEGORY)
        except Exception as exc:
            print(f"[news] feed failed {url}: {exc}", flush=True)
            continue
        for item in raw_items:
            summary = summarize_news(item["title"], item["summary"], item["link"])
            results.append({
                "title": item["title"], "link": item["link"],
                "summary": summary, "source": source_label,
            })
    return results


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
# (see `_wake_mode`). Read by `_stackable_windows`.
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


def _close_all() -> None:
    global workspace_destroying
    workspace_destroying = True
    stop_event.set()
    weather_refresh_event.set()
    jira_refresh_event.set()
    news_refresh_event.set()
    for w in (mini_window, mini_surface_window, mini_panel_window, orb_window, recent_window,
              news_window, jira_window, sys_window, bar_window, workspace_window):
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass


def _close_all_soon() -> None:
    """Close every window just after the current ``js_api`` call returns.

    A pywebview ``js_api`` call runs on a worker thread and returns its result
    with ``evaluate_js``, which queues the JS callback on the main loop and then
    blocks on a semaphore until the main thread runs it (``webview.util
    .js_bridge_call`` -> ``cocoa.evaluate_js``). If the handler destroys the
    window first, ``windowWillClose_`` stops the run loop, the completion never
    runs and the (non-daemon) worker blocks forever -- the process hangs with
    the window already gone. That is the large orb's close button. Destroying
    synchronously or from an immediate thread both lose that race (verified with
    an off-screen pywebview probe); a short timer lets the ``js_api`` return and
    the completion fire first. ``Window.destroy`` already marshals the native
    close to the main thread, so tearing down from the timer thread is safe.
    """
    threading.Timer(0.3, _close_all).start()


def _toggle_workspace() -> None:
    """Raise or lower the Freeda Workspace overlay (bar grid button / hotkey)."""
    global workspace_open
    win = workspace_window
    if win is None:
        return
    try:
        if workspace_open:
            win.hide()
            workspace_open = False
        else:
            win.show()
            mini_orb.raise_window(win)
            workspace_open = True
    except Exception:  # noqa: BLE001
        pass


def _present_workspace() -> None:
    """Show and raise the workspace so an approval card is actually visible.

    Approval requests can originate from the orb or a background tool, so the
    window must come forward before the card is rendered -- a prompt nobody can
    see would just time out and deny the action.
    """
    global workspace_open
    win = workspace_window
    if win is None:
        return
    try:
        win.show()
        mini_orb.raise_window(win)
        workspace_open = True
    except Exception:  # noqa: BLE001
        pass


def _workspace_closing() -> bool:
    """Title-bar close hides the overlay instead of destroying it.

    Returning False cancels the native close; ``_close_all`` flips
    ``workspace_destroying`` first so quitting still tears the window down.
    """
    global workspace_open
    if workspace_destroying:
        return True
    workspace_open = False
    try:
        if workspace_window is not None:
            workspace_window.hide()
    except Exception:  # noqa: BLE001
        pass
    return False


class BarApi:
    def refresh_weather(self) -> None:
        weather_refresh_event.set()
    def toggle_workspace(self) -> None:
        _toggle_workspace()
    def close_all(self) -> None:
        _close_all_soon()


class SysApi:
    def close_all(self) -> None:
        _close_all_soon()


class JiraApi:
    def get_details(self, key: str) -> Dict[str, Any]:
        try:
            return _jira_fetch_details(key)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    def refresh(self) -> None:
        jira_refresh_event.set()

    def close_all(self) -> None:
        _close_all_soon()


class NewsApi:
    def open_link(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def refresh(self) -> None:
        _news_start_refresh()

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
        _news_start_refresh()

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
            _news_start_refresh()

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
        _save_news_saved()
        _news_render(news_items_cache, news_status_cache)

    def delete_saved(self, url: str) -> None:
        global NEWS_SAVED
        before = len(NEWS_SAVED)
        NEWS_SAVED = [s for s in NEWS_SAVED if s.get("link") != url]
        if len(NEWS_SAVED) != before:
            _save_news_saved()
            _news_render(news_items_cache, news_status_cache)

    def clear_saved(self) -> None:
        global NEWS_SAVED
        NEWS_SAVED = []
        _save_news_saved()
        _news_render(news_items_cache, news_status_cache)

    def close_all(self) -> None:
        _close_all_soon()


# The big orb's JS bridge lives in assistant.py: it routes a request by the Brain/Work modes,
# drives both orbs' states and the voice, and serves the launcher orb's input too.
OrbApi = assistant.OrbApi


# ===========================================================================
# Background loops
# ===========================================================================
def weather_loop() -> None:
    while not stop_event.is_set():
        weather_refresh_event.clear()
        payload = fetch_weather()
        if payload.get("ok"):
            print(f"[weather] {payload['temp']}° code {payload['code']} at {payload['updated']}", flush=True)
        if bar_window is not None:
            try:
                bar_window.evaluate_js(f"setWeather({json.dumps(payload)})")
            except Exception:
                break
        wait = WEATHER_REFRESH_SECONDS if payload.get("ok") else 60
        weather_refresh_event.wait(wait)


def sys_poll_loop() -> None:
    psutil.cpu_percent(percpu=True, interval=None)
    cpu_hist: Deque[float] = deque(maxlen=SYS_HISTORY)
    down_hist: Deque[float] = deque(maxlen=SYS_HISTORY)
    up_hist: Deque[float] = deque(maxlen=SYS_HISTORY)
    read_hist: Deque[float] = deque(maxlen=SYS_HISTORY)
    write_hist: Deque[float] = deque(maxlen=SYS_HISTORY)
    last_net = psutil.net_io_counters()
    last_io = psutil.disk_io_counters()
    last_t = time.monotonic()
    cache: Dict[str, Any] = {
        "pressure": "Unknown", "compressed": 0, "gpu": None,
        "procs": {"cpu": [], "mem": []}, "battery": None,
        "thermal": {"text": "Unknown", "level": "none"},
        "fan": None, "disk": _read_disk_usage(),
    }
    tick = 0
    while not stop_event.is_set():
        started = time.monotonic()
        try:
            if tick % 2 == 0: cache["gpu"] = _read_gpu()
            if tick % 3 == 0: cache["procs"] = _read_top_processes()
            if tick % 5 == 0:
                cache["pressure"] = _read_pressure()
                cache["compressed"] = _read_compressed_bytes()
            if tick % 15 == 0:
                cache["battery"] = _read_battery()
                cache["thermal"] = _read_thermal()
                cache["fan"] = _read_fan()
                cache["disk"] = _read_disk_usage()

            now = time.monotonic(); dt = max(0.001, now - last_t); last_t = now
            cores = psutil.cpu_percent(percpu=True, interval=None)
            total_cpu = sum(cores) / len(cores) if cores else 0.0
            cpu_hist.append(total_cpu)
            try: load = list(psutil.getloadavg())
            except (AttributeError, OSError): load = [0.0, 0.0, 0.0]

            vm = psutil.virtual_memory(); sw = psutil.swap_memory()
            total = float(vm.total); used = total - float(vm.available)
            wired = float(getattr(vm, "wired", 0))
            comp = float(cache["compressed"])
            app = max(0.0, used - wired - comp)

            net = psutil.net_io_counters()
            down = (net.bytes_recv - last_net.bytes_recv) / dt
            up = (net.bytes_sent - last_net.bytes_sent) / dt
            last_net = net; down_hist.append(down); up_hist.append(up)

            io = psutil.disk_io_counters()
            if io is not None and last_io is not None:
                rd = (io.read_bytes - last_io.read_bytes) / dt
                wr = (io.write_bytes - last_io.write_bytes) / dt
                last_io = io
            else:
                rd = wr = 0.0
            read_hist.append(rd); write_hist.append(wr)

            disk = dict(cache["disk"])
            disk.update({"read": rd, "write": wr,
                         "read_hist": list(read_hist), "write_hist": list(write_hist)})

            data = {
                "chip": CHIP, "host": HOST,
                "uptime": _fmt_uptime(time.time() - psutil.boot_time()),
                "time": time.strftime("%H:%M:%S"),
                "cpu": {"total": total_cpu, "cores": cores, "groups": GROUPS,
                        "load": load, "hist": list(cpu_hist)},
                "mem": {"pct": 100.0 * used / total,
                        "used_gb": used / 1e9, "total_gb": total / 1e9,
                        "wired_gb": wired / 1e9, "compressed_gb": comp / 1e9,
                        "app_gb": app / 1e9, "swap_used_gb": sw.used / 1e9,
                        "pressure": cache["pressure"]},
                "gpu": cache["gpu"], "disk": disk,
                "net": {"down": down, "up": up,
                        "down_hist": list(down_hist), "up_hist": list(up_hist)},
                "procs": cache["procs"], "battery": cache["battery"],
                "thermal": cache["thermal"], "fan": cache["fan"],
            }
            if sys_window is not None:
                sys_window.evaluate_js(f"update({json.dumps(data)})")
        except Exception as exc:  # noqa: BLE001
            print(f"[metrics] {type(exc).__name__}: {exc}", flush=True)
            if sys_window is None:
                break
        tick += 1
        elapsed = time.monotonic() - started
        stop_event.wait(max(0.05, SYS_TICK - elapsed))


def jira_poll_loop() -> None:
    print(f"[jira] JQL: {JIRA_JQL}", flush=True)
    while not stop_event.is_set():
        jira_refresh_event.clear()
        started = time.monotonic()
        if jira_window is not None:
            try:
                jira_window.evaluate_js("setRefreshing(true)")
            except Exception:
                break
        payload: Dict[str, Any] = {
            "board": f"Board {JIRA_BOARD_ID} · active sprint",
            "time": time.strftime("%H:%M:%S"),
            "status": "Fetching…",
            "issues": [],
            "error": None,
        }
        try:
            raw = jira_client.get_board_issues(
                board_id=JIRA_BOARD_ID, jql=JIRA_JQL, max_results=JIRA_MAX_ISSUES
            )
            issues = _jira_sort_priority(_jira_filter_primary(raw))
            hidden = len(raw) - len(issues)
            payload["issues"] = issues
            extra = ""
            if hidden > 0:
                extra = f" · {hidden} sub-task{'s' if hidden != 1 else ''} hidden"
            payload["status"] = (
                f"Updated {time.strftime('%H:%M')} · {len(issues)} issue(s){extra}"
                f" · next {time.strftime('%H:%M', time.localtime(time.time() + JIRA_POLL_SECONDS))}"
            )
        except PermissionError as exc:
            payload["status"] = "Authentication error"
            payload["error"] = (
                f"Authentication failed: {exc}\n\n"
                "Check JIRA_EMAIL and JIRA_TOKEN in your .env file."
            )
        except Exception as exc:
            payload["status"] = "Fetch error"
            payload["error"] = f"{type(exc).__name__}: {exc}"
        if jira_window is not None:
            try:
                jira_window.evaluate_js(f"render({json.dumps(payload)})")
            except Exception:
                break
        elapsed = time.monotonic() - started
        jira_refresh_event.wait(max(1.0, JIRA_POLL_SECONDS - elapsed))


def _news_render(items: List[Dict[str, str]], status: str) -> None:
    global news_items_cache, news_status_cache, news_items_by_link
    news_items_cache = items
    news_status_cache = status
    news_items_by_link = {i["link"]: i for i in items}
    if news_window is None:
        return
    try:
        news_window.load_html(render_news_page(
            items, status, active_tab, active_sub, busy_now=news_busy
        ))
    except Exception:
        traceback.print_exc()


def _news_fetch_worker() -> None:
    global news_busy
    try:
        tab, sub = active_tab, active_sub
        items = _news_fetch_and_summarize(tab, sub)
        status = f"Updated {time.strftime('%H:%M')} · {len(items)} stories"
        with news_busy_lock:
            news_busy = False
        _news_render(items, status)
    except BaseException as exc:
        traceback.print_exc()
        with news_busy_lock:
            news_busy = False
        _news_render(news_items_cache, f"Refresh failed: {type(exc).__name__}: {exc}")


def _news_start_refresh() -> None:
    global news_busy
    with news_busy_lock:
        if news_busy:
            return
        news_busy = True
    _news_render(news_items_cache, "Fetching feeds and summarizing…")
    threading.Thread(target=_news_fetch_worker, daemon=True).start()


def news_periodic_loop() -> None:
    while not stop_event.is_set():
        news_refresh_event.wait(NEWS_REFRESH_SECONDS)
        if stop_event.is_set():
            break
        if news_refresh_event.is_set():
            news_refresh_event.clear()
            continue
        _news_start_refresh()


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
        s = webview.screens[0]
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
    a = get_screen_area()
    ux, uy, uw, uh = a["ux"], a["uy"], a["uw"], a["uh"]
    m, g = SCREEN_MARGIN, LAYOUT_GAP
    side = _clamp(round(uw * SIDE_FRACTION), SIDE_MIN, SIDE_MAX)
    avail = max(300, uh - 2 * m)

    # Top-Right Column (System + Jira)
    right_x = ux + uw - m - side
    top = uy + m
    
    # Calculate Jira's Y position first, because we need to align News with it
    mini_reserve = (MINI_SIZE - MINI_GLOW) + g - m
    rem_right = avail - 2 * g - mini_reserve
    sys_h = _clamp(int(rem_right * 0.50), SYS_MIN, max(SYS_MIN, rem_right - 260))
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
    orb_w = _clamp(uw - 2 * (side + m + g), 320, ORB_WIDTH)
    orb_h = min(ORB_HEIGHT, avail)
    orb_x = a["cx"] - orb_w // 2
    orb_y = uy + (uh - orb_h) // 2

    # Weather bar sits directly above the orb
    bar_w = orb_w + 2 * BAR_PAD
    bar_x = orb_x - BAR_PAD
    bar_y = orb_y - BAR_HEIGHT - g

    # Workspace overlay: hidden until the bar's grid button raises it.
    ws_w = _clamp(int(uw * 0.86), 900, 1280)
    ws_h = _clamp(int(uh * 0.88), 620, 900)
    ws_x = ux + (uw - ws_w) // 2
    ws_y = uy + (uh - ws_h) // 2

    return {
        "bar":    (bar_x, bar_y, bar_w, BAR_HEIGHT),
        "sys":    (right_x, sys_y, side, sys_h),
        "jira":   (right_x, jira_y, side, jira_h),
        "news":   (left_x, top, side, news_h),
        "recent": (left_x, recent_y, side, recent_h),
        "orb":    (orb_x, orb_y, orb_w, orb_h),
        "mini":   (ux + uw - MINI_SIZE, uy + uh - MINI_SIZE, MINI_SIZE, MINI_SIZE),
        "workspace": (ws_x, ws_y, ws_w, ws_h),
    }


def mini_geometry(expanded: bool, radial: bool = False) -> Tuple[int, int, int, int]:
    """Launcher rect anchored at bottom-right, sized for orb, panel, or app fan."""
    a = get_screen_area()
    right, bottom = a["ux"] + a["uw"], a["uy"] + a["uh"]
    if not radial and not expanded:
        return (right - MINI_SIZE, bottom - MINI_SIZE, MINI_SIZE, MINI_SIZE)
    max_w = max(MINI_SIZE, a["uw"] - 2 * SCREEN_MARGIN)
    max_h = max(MINI_SIZE, a["uh"] - 2 * SCREEN_MARGIN)
    panel_w = min(MINI_PANEL_W + MINI_PANEL_GAP + MINI_SIZE, max_w) if expanded else MINI_SIZE
    panel_h = max(MINI_SIZE, MINI_PANEL_H) if expanded else MINI_SIZE
    radial_size = min(MINI_RADIAL_SIZE, max_w, max_h) if radial else MINI_SIZE
    w = max(panel_w, radial_size)
    h = max(panel_h, radial_size)
    return (right - w, bottom - h, w, h)


def mini_panel_geometry() -> Tuple[int, int, int, int]:
    """Rect for the prompt-box window: card + quick input, left of the orb (0078)."""
    a = get_screen_area()
    right, bottom = a["ux"] + a["uw"], a["uy"] + a["uh"]
    max_w = max(MINI_SIZE, a["uw"] - 2 * SCREEN_MARGIN)
    # The same card width the single-window launcher gives the panel: the
    # expanded window minus the clear space and the orb.
    w = min(MINI_PANEL_W + MINI_SIZE - 4, max_w)
    h = max(MINI_SIZE, MINI_PANEL_H)
    gap = 19   # keeps the card just clear of the orb (orb left minus 19)
    return (right - MINI_SIZE - gap - w, bottom - h, w, h)


def media_dock_anchor() -> Tuple[int, int]:
    """Anchor the compact media controls beside the launcher orb or its panel."""
    x, y, _w, _h = mini_geometry(False)
    if mini_orb.panel_open:
        px, py, pw, _ph = mini_geometry(True)
        return px + pw - 14, py - 44 - 6
    return x + 16, y + 37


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
        if name == "mini":
            x, y, w, h = mini_geometry(mini_orb.panel_open, mini_orb.radial_open)
        try:
            win.resize(w, h)
            win.move(x, y)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def _stackable_windows() -> List[Tuple[str, Optional[webview.Window]]]:
    """Every window the launcher orb raises/lowers.

    On the dashboard that is the whole desktop set (the big orb is last, so it
    ends up on top); in `full` the big orb is the only other window.
    """
    if WINDOW_MODE == "dashboard":
        return [
            ("bar", bar_window), ("sys", sys_window), ("jira", jira_window),
            ("news", news_window), ("recent", recent_window), ("orb", orb_window),
        ]
    return [("orb", orb_window)]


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


def _wake_mode() -> str:
    """Which windows to open, from the launch arguments.

    ``orb``       the big orb page only, with its full UI (the default).
    ``mini``      the launcher orb only.
    ``full``      both orbs (launcher + big).
    ``dashboard`` everything: both orbs, the clock/system/Jira/news/recent
                  widgets, and the workspace overlay.
    """
    args = {arg.lstrip("-") for arg in sys.argv[1:]}
    for mode in ("dashboard", "full", "mini"):
        if mode in args:
            return mode
    return "orb"


def _relayout_orb() -> None:
    """Re-fit the lone big orb to the current screen (assistant 'L')."""
    if orb_window is None:
        return
    x, y, w, h = compute_layout()["orb"]
    try:
        orb_window.resize(w, h)
        orb_window.move(x, y)
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def _main_orb() -> None:
    """Run only the big orb page, with its full UI (`freeda wake`).

    The launcher orb, the desktop widgets, and the workspace are not created,
    so the orb stands alone: it shows its state, takes input, uses the mic,
    switches modes, speaks, and runs turns.
    """
    global orb_window, WINDOW_MODE
    WINDOW_MODE = "orb"

    kwargs: Dict[str, Any] = {}
    if TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = FALLBACK_BG

    print(f"[layout] screen={get_screen_area()}", flush=True)
    print("[layout] orb only (freeda wake)", flush=True)

    x, y, w, h = compute_layout()["orb"]
    orb_window = webview.create_window(
        "Freeda", html=ORB_PAGE,
        frameless=True, easy_drag=False, resizable=False,
        js_api=OrbApi(), x=x, y=y, width=w, height=h, **kwargs,
    )
    assistant.configure(
        client=_client, orb_window=lambda: orb_window, system_prompt=SYSTEM_PROMPT,
        close_all=_close_all_soon, relayout=_relayout_orb,
    )
    threading.Thread(target=lambda: assistant.Z._kokoro_model(), daemon=True).start()

    def on_orb_loaded() -> None:
        try:
            orb_window.move(x, y)
        except Exception:  # noqa: BLE001
            pass
        # Float the orb above other apps, as it does on the dashboard.
        mini_orb.raise_window(orb_window, mini_orb.LEVEL_ORB)

    orb_window.events.loaded += on_orb_loaded

    try:
        webview.start(debug=False)
    finally:
        stop_event.set()


def _relayout_mini() -> None:
    """Re-fit the lone launcher orb to the current screen (assistant 'L')."""
    if mini_window is None:
        return
    try:
        if mini_orb.SPLIT and mini_surface_window is not None:
            # The orb's box is fixed; only the fan and prompt-box windows follow
            # the screen (`_place` refits both).
            x, y, w, h = mini_geometry(False)
            mini_window.resize(w, h)
            mini_window.move(x, y)
            mini_orb._place()
        else:
            x, y, w, h = mini_geometry(mini_orb.panel_open, mini_orb.radial_open)
            mini_window.resize(w, h)
            mini_window.move(x, y)
    except Exception:  # noqa: BLE001
        traceback.print_exc()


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
    "workspace": "workspace.py",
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


def _orb_pids() -> List[int]:
    """PIDs of a big orb on disk, from the same table the other markers use.

    ``freeda.py --mini`` is this launcher, not an orb, so it is never counted;
    any other ``freeda.py`` (the bare orb, ``--full``, ``--dashboard``) has a
    big orb in it.
    """
    want = os.path.join(_MINI_APP_ROOT, _ORB_SCRIPT)
    mine = os.getpid()
    found: List[int] = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            pid = int(proc.info["pid"])
            cmdline = [part for part in (proc.info.get("cmdline") or []) if part]
        except (psutil.Error, TypeError, ValueError):
            continue
        if pid == mine:
            continue
        if want not in {os.path.abspath(part) for part in cmdline}:
            continue
        if any(flag in cmdline for flag in _ORB_NOT_ORB_FLAGS):
            continue
        found.append(pid)
    return found


def _mini_app_pids_map() -> Dict[str, List[int]]:
    """PIDs of every fan app, from one pass over the process table.

    Apps are found by their command line rather than by remembered handles, so
    an app started from the CLI (or the Dock) is raised (and shown as open) by
    its icon too, instead of a second copy being opened on top of it. Apps that
    share a script are told apart by their own flag.
    """
    wants = {script: os.path.join(_MINI_APP_ROOT, script)
             for script in set(MINI_APP_SCRIPTS.values())}
    runs: List[Tuple[str, int, List[str]]] = []
    mine = os.getpid()
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            pid = int(proc.info["pid"])
            cmdline = [part for part in (proc.info.get("cmdline") or []) if part]
        except (psutil.Error, TypeError, ValueError):
            continue
        if pid == mine:
            continue
        # Compare absolute paths for the script, but keep the raw arguments:
        # abspath() would turn a flag like --movies into a path.
        paths = {os.path.abspath(part) for part in cmdline}
        for script, want in wants.items():
            if want in paths:
                runs.append((script, pid, cmdline))
                break
    found: Dict[str, List[int]] = {name: [] for name in MINI_APP_SCRIPTS}
    for name, script in MINI_APP_SCRIPTS.items():
        flags = MINI_APP_ARGS.get(name, [])
        # An app with no flag of its own must not claim a sibling's process:
        # the movie player is the video player started with --movies.
        siblings = [flag
                    for other, same in MINI_APP_SCRIPTS.items() if same == script and other != name
                    for flag in MINI_APP_ARGS.get(other, [])]
        for run_script, pid, cmdline in runs:
            if run_script != script:
                continue
            if flags:
                if all(flag in cmdline for flag in flags):
                    found[name].append(pid)
            elif not any(flag in cmdline for flag in siblings):
                found[name].append(pid)
    return found


def _mini_app_pids(app: str) -> List[int]:
    """PIDs of one fan app (a key of ``MINI_APP_SCRIPTS``)."""
    return _mini_app_pids_map().get(app, [])


def _frontmost_pid() -> int:
    """The PID of the app macOS has in front, or 0 when it cannot be read."""
    try:
        from AppKit import NSWorkspace  # type: ignore
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(app.processIdentifier()) if app is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def _owned_app_window(name: str) -> Any:
    """A window this process already has for ``name``, if any.

    On the dashboard the workspace, the media players and the big orb are
    windows here, so they count as open even though no separate process runs.
    """
    if name == "workspace":
        return workspace_window
    if name == ORB_APP:
        return orb_window
    if name in ("music", "video"):
        hub = media_player.HUB
        return hub.music if name == "music" else hub.video
    return None


def _window_in_front(win: Any) -> bool:
    """True when this process owns ``win`` and it is the key window."""
    try:
        from AppKit import NSApp  # type: ignore
        ns = mini_orb._ns_window(win)
        key = NSApp.keyWindow() if NSApp is not None else None
        return ns is not None and key is not None and bool(ns.isEqual_(key))
    except Exception:  # noqa: BLE001
        return False


def _app_state(win: Any, pids: List[int], front_pid: int) -> Dict[str, bool]:
    """One marker's ``open``/``front``, from a window here or pids on disk."""
    return {
        "open": win is not None or bool(pids),
        "front": _window_in_front(win) if win is not None
                 else bool(pids) and front_pid in pids,
    }


def mini_app_states() -> Dict[str, Dict[str, bool]]:
    """Open/front state for the markers, so the fan can show what is running.

    ``open`` is an app this process owns (the dashboard's workspace, media
    players and big orb) or a process of ours on disk; ``front`` is the one the
    user is actually looking at, which the marker shows by standing a little
    taller.
    """
    pids = _mini_app_pids_map()
    front_pid = _frontmost_pid()
    states: Dict[str, Dict[str, bool]] = {}
    for name, script in MINI_APP_SCRIPTS.items():
        states[name] = _app_state(_owned_app_window(name), pids.get(name, []), front_pid)
    # The Freeda marker: this process's own big orb (on the dashboard), else a
    # `freeda.py` on disk that is not another launcher (decision 0076).
    states[ORB_APP] = _app_state(_owned_app_window(ORB_APP), _orb_pids(), front_pid)
    return states


def _raise_mini_app(pids: List[int]) -> None:
    """Bring another process's windows to the front, the way ``open -a`` does.

    ``NSRunningApplication`` activation needs no accessibility permission, and
    the call belongs on the GUI thread, so it goes through the main queue when
    there is one.
    """
    def work() -> None:
        try:
            from AppKit import (  # type: ignore
                NSApplicationActivateIgnoringOtherApps,
                NSRunningApplication,
            )
        except Exception:  # noqa: BLE001
            return
        for pid in pids:
            try:
                app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                if app is None:
                    continue
                app.unhide()
                app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
            except Exception:  # noqa: BLE001
                continue

    try:
        from PyObjCTools import AppHelper  # type: ignore
        AppHelper.callAfter(work)
    except Exception:  # noqa: BLE001
        work()


def _start_mini_app(name: str, script: str) -> subprocess.Popen:
    """Start one fan app, detached, logging to ~/.freeda/logs/<app>.log."""
    log_dir = os.path.join(os.path.expanduser("~"), ".freeda", "logs")
    os.makedirs(log_dir, exist_ok=True)
    env = os.environ.copy()
    extra = [p for p in ("/opt/homebrew/bin", "/usr/local/bin") if os.path.isdir(p)]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])
    with open(os.path.join(log_dir, f"{name}.log"), "wb") as log:
        proc = subprocess.Popen(
            [sys.executable, os.path.join(_MINI_APP_ROOT, script), *MINI_APP_ARGS.get(name, [])],
            env=env, cwd=_MINI_APP_ROOT,
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    # Reap it when it quits, so a closed app leaves no zombie behind.
    threading.Thread(target=proc.wait, daemon=True).start()
    print(f"[apps] opened {name} (pid {proc.pid})", flush=True)
    return proc


def _present_orb() -> None:
    """Show and raise this process's own big orb (the dashboard's)."""
    win = orb_window
    if win is None:
        return
    try:
        win.show()
        mini_orb.raise_window(win, mini_orb.LEVEL_ORB)
    except Exception:  # noqa: BLE001
        pass


def open_mini_app(name: str) -> Dict[str, Any]:
    """Start the app behind a launcher fan icon, or raise it if it is already up.

    A click never starts a second copy: an app that is already running (or
    already a window here) is just brought to the front, so the icons behave
    like Dock tiles. Closing stays with the app's own window (its close button,
    or Cmd+W).
    """
    if name == "workspace" and workspace_window is not None:
        _present_workspace()
        return {"app": name, "open": True, "raised": True}
    if name in ("music", "video") and media_player.present(name):
        print(f"[apps] raised the dashboard's {name} player", flush=True)
        return {"app": name, "open": True, "raised": True}
    if name == ORB_APP:
        # The big orb, which is `freeda.py` itself: raise the one running (this
        # process's own on the dashboard, or a standalone one on disk), or start
        # a standalone orb when there is none.
        win = _owned_app_window(name)
        if win is not None:
            print("[apps] raised this window's big orb", flush=True)
            _present_orb()
            return {"app": name, "open": True, "raised": True}
        with _mini_apps_lock:
            pids = _orb_pids()
            if pids:
                print(f"[apps] raising the big orb (pid {pids[0]})", flush=True)
                _raise_mini_app(pids)
                return {"app": name, "open": True, "raised": True, "pids": pids}
            try:
                _start_mini_app(name, _ORB_SCRIPT)
            except OSError as exc:
                print(f"[apps] could not open the big orb: {exc}", flush=True)
                return {"app": name, "open": False, "error": str(exc)}
        return {"app": name, "open": True}
    script = MINI_APP_SCRIPTS.get(name)
    if script is None:
        return {"app": name, "open": False, "error": "Unknown app."}
    with _mini_apps_lock:
        pids = _mini_app_pids(name)
        if pids:
            print(f"[apps] raising {name} (pid {pids[0]})", flush=True)
            _raise_mini_app(pids)
            return {"app": name, "open": True, "raised": True, "pids": pids}
        try:
            _start_mini_app(name, script)
        except OSError as exc:
            print(f"[apps] could not open {name}: {exc}", flush=True)
            return {"app": name, "open": False, "error": str(exc)}
    return {"app": name, "open": True}


def _mini_split_enabled() -> bool:
    """Whether the launcher runs as several windows (the default).

    The multi-window launcher is the default (decisions 0075 and 0078). Set
    ``FREEDA_MINI_SPLIT=0`` (or ``false``/``off``/``no``) to fall back to the
    single window.
    """
    value = os.environ.get("FREEDA_MINI_SPLIT")
    if value is None:
        return True
    return value.strip().lower() not in ("0", "false", "off", "no")


def _main_mini() -> None:
    """Run just the launcher orb, with its full panel and quick input.

    This is `freeda wake mini`: the orb shows its state, takes input, speaks,
    and runs turns, but the clock/system/jira/news/recent/orb and workspace
    windows are never created. With nothing else to stack, the orb no longer
    controls the other widgets' layering -- clicking it keeps it in front
    (see ``mini_orb.standalone``).
    """
    global mini_window, mini_surface_window, mini_panel_window, WINDOW_MODE
    WINDOW_MODE = "mini"

    kwargs: Dict[str, Any] = {}
    if TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = FALLBACK_BG

    print(f"[layout] screen={get_screen_area()}", flush=True)
    print("[layout] launcher orb only (freeda wake mini)", flush=True)

    split = _mini_split_enabled()
    mini_orb.use_split(split)

    # The fan and the prompt box each get their own window, so the orb window
    # can stay one fixed size and opening the box never moves the fan. All start
    # hidden: each is ordered in only while it is showing (decisions 0075, 0078).
    mini_surface_window = None
    mini_panel_window = None
    if split:
        sx, sy, sw, sh = mini_geometry(False)
        mini_surface_window = webview.create_window(
            "Freeda Launcher Fan", html=mini_orb.SURFACE_PAGE, min_size=(40, 40),
            frameless=True, easy_drag=False, on_top=True, resizable=False,
            hidden=True, js_api=mini_orb.Api(), x=sx, y=sy, width=sw, height=sh, **kwargs,
        )
        px, py, pw, ph = mini_panel_geometry()
        mini_panel_window = webview.create_window(
            "Freeda Launcher Prompt", html=mini_orb.PANEL_PAGE, min_size=(40, 40),
            frameless=True, easy_drag=False, on_top=True, resizable=False,
            hidden=True, js_api=mini_orb.Api(), x=px, y=py, width=pw, height=ph, **kwargs,
        )

    x, y, w, h = mini_geometry(False)
    mini_window = webview.create_window(
        "Freeda Launcher", html=mini_orb.ORB_PAGE if split else mini_orb.PAGE, min_size=(40, 40),
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        js_api=mini_orb.Api(), x=x, y=y, width=w, height=h, **kwargs,
    )
    # No stackable widgets: `apply()` only ever raises this orb.
    mini_orb.standalone = True
    mini_orb.attach(mini_window, lambda: [], geometry=mini_geometry, orb_size=MINI_SIZE)
    if split and mini_surface_window is not None:
        print("[layout] three-window launcher (FREEDA_MINI_SPLIT)", flush=True)
        mini_orb.attach_surface(mini_surface_window, geometry=mini_geometry)
    if split and mini_panel_window is not None:
        mini_orb.attach_panel(mini_panel_window, geometry=mini_panel_geometry)
    mini_orb.on_ask = lambda text: assistant.ask(text, source="mini")
    mini_orb.on_app = open_mini_app
    mini_orb.on_app_states = mini_app_states
    assistant.configure(
        client=_client, orb_window=lambda: mini_window, system_prompt=SYSTEM_PROMPT,
        close_all=_close_all_soon, relayout=_relayout_mini,
    )
    threading.Thread(target=lambda: assistant.Z._kokoro_model(), daemon=True).start()

    def on_mini_loaded() -> None:
        mini_orb.on_loaded()
        mini_orb.apply(mini_orb.mode)

    mini_window.events.loaded += on_mini_loaded

    if split and mini_surface_window is not None:
        mini_surface_window.events.loaded += mini_orb.on_surface_loaded
    if split and mini_panel_window is not None:
        mini_panel_window.events.loaded += mini_orb.on_panel_loaded

    def _post_start() -> None:
        for _ in range(3):
            time.sleep(0.8)
            mini_orb.apply(mini_orb.mode)

    try:
        webview.start(_post_start, debug=False)
    finally:
        stop_event.set()


def _launcher_face_uri() -> str:
    """The launcher's Dock icon as a data URI, for the fan's Freeda marker.

    The same icon files the Dock identity uses, so the two cannot drift apart
    (decision 0076). Downscaled for the 32 px marker: the committed avatar is
    ~100 KB, which has no business inside the page text.
    """
    path = next((os.path.join(_MINI_APP_ROOT, name)
                 for name in FREEDA_IDENTITY.icons
                 if os.path.isfile(os.path.join(_MINI_APP_ROOT, name))), None)
    if path is None:
        return ""
    try:
        from PIL import Image  # type: ignore
        import io

        with Image.open(path) as image:
            small = image.convert("RGBA")
            small.thumbnail((128, 128))
            buffer = io.BytesIO()
            small.save(buffer, format="PNG", optimize=True)
        data = buffer.getvalue()
    except Exception:  # noqa: BLE001 - a missing Pillow must not break the fan
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return ""
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def main() -> None:
    global WINDOW_MODE

    mode = _wake_mode()
    if mode in ("mini", "orb"):
        # Both orbs run under the one Dock identity, so they share a tile.
        FREEDA_IDENTITY.adopt(sys.argv[1:])
    # The fan's Freeda marker wears that same face (no-op if it cannot be read).
    face = _launcher_face_uri()
    mini_orb.configure_face(face)
    print(f"[layout] fan marker face: {'dock icon' if face else 'drawn glyph'} ({len(face)} chars)",
          flush=True)
    WINDOW_MODE = mode
    if mode == "mini":
        _main_mini()
        return
    if mode == "orb":
        _main_orb()
        return
    _main_desktop(mode)


def _main_desktop(mode: str) -> None:
    """Create the windows for `full` (both orbs) or `dashboard` (everything)."""
    global bar_window, sys_window, jira_window, news_window, recent_window
    global orb_window, mini_window, workspace_window

    dashboard = mode == "dashboard"

    kwargs: Dict[str, Any] = {}
    if TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = FALLBACK_BG

    lay = compute_layout()
    print(f"[layout] screen={get_screen_area()}", flush=True)
    print("[layout] " + ("dashboard (both orbs + clock/system/Jira/news/recent/workspace)"
                         if dashboard else "both orbs (freeda wake full)"), flush=True)
    for _name, _g in lay.items():
        print(f"[layout] {_name:<7} x={_g[0]} y={_g[1]} w={_g[2]} h={_g[3]}", flush=True)

    def geom(name: str) -> Dict[str, int]:
        x, y, w, h = lay[name]
        return {"x": x, "y": y, "width": w, "height": h}
    if dashboard:
        bar_page = BAR_PAGE.replace("__LOCALE__", LOCALE).replace(
            "__HOUR12__", "true" if HOUR12 else "false"
        )
        jira_page = JIRA_PAGE.replace("__CSS__", JIRA_CSS)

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
            "News", html=render_news_page([], "Starting...", active_tab, active_sub, False),
            frameless=True, easy_drag=False, resizable=True,
            js_api=NewsApi(), **geom("news"), **kwargs,
        )
        recent_window = webview.create_window(
            "Recent Work", html=recent_work.PAGE,
            frameless=True, easy_drag=False, resizable=True,
            js_api=recent_work.Api(), **geom("recent"), **kwargs,
        )
        recent_work.attach(recent_window, stop_event, _close_all_soon)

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
    workspace_window = None
    if dashboard:
        workspace_api = workspace.WorkspaceApi()
        workspace_api.set_presenter(_present_workspace)
        workspace_window = webview.create_window(
            "Freeda Workspace", html=workspace.PAGE, js_api=workspace_api,
            frameless=True, easy_drag=False,
            hidden=True, min_size=(900, 600), on_top=False,
            **geom("workspace"), **kwargs,
        )
        workspace.attach(workspace_window, workspace_api)
        workspace_window.events.loaded += workspace_api.sync_state
        workspace_window.events.closed += lambda *args: workspace_api.detach()
        workspace_window.events.closing += _workspace_closing

    # The launcher orb stacks whatever else is on screen: the whole desktop
    # set on the dashboard, the big orb alone in `full`.
    mini_orb.standalone = False
    mini_orb.attach(mini_window, _stackable_windows, geometry=mini_geometry, orb_size=MINI_SIZE)
    mini_orb.on_ask = lambda text: assistant.ask(text, source="mini")
    mini_orb.on_app = open_mini_app
    mini_orb.on_app_states = mini_app_states
    if dashboard:
        media_player.configure(screen_area=get_screen_area, stop_event=stop_event,
                               window_kwargs=kwargs, dock_anchor=media_dock_anchor)
        mini_orb.on_layout = media_player.relayout_dock
    else:
        mini_orb.on_layout = None
    assistant.configure(
        client=_client, orb_window=lambda: orb_window, system_prompt=SYSTEM_PROMPT,
        close_all=_close_all_soon, relayout=apply_layout,
    )
    threading.Thread(target=lambda: assistant.Z._kokoro_model(), daemon=True).start()

    started = {"bar": False, "sys": False, "jira": False, "news": False}
    placed: set = set()

    def place(name: str, win: Optional[webview.Window]) -> None:
        if win is None or name in placed:
            return
        placed.add(name)
        x, y, _w, _h = lay[name]
        try:
            win.move(x, y)
        except Exception:  # noqa: BLE001
            pass
        mini_orb.apply(mini_orb.mode)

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

    if dashboard:
        bar_window.events.loaded += on_bar_loaded
        sys_window.events.loaded += on_sys_loaded
        jira_window.events.loaded += on_jira_loaded
        news_window.events.loaded += on_news_loaded
        recent_window.events.loaded += on_recent_loaded
    orb_window.events.loaded += on_orb_loaded
    mini_window.events.loaded += on_mini_loaded

    def _post_start() -> None:
        for _ in range(3):
            time.sleep(0.8)
            mini_orb.apply(mini_orb.mode)

    try:
        webview.start(_post_start, debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
