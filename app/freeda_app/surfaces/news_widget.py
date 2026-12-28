"""News widget — four-tab RSS reader with local Qwen summaries.

Tabs:
  * Local          — Standard Media (Kenya) with sub-tabs for each category
  * International  — BBC with sub-tabs for each category
  * Favourites     — TechCrunch feed tab
  * Saved          — articles you've saved via the ribbon icon

Save behaviour:
  * Ribbon toggles — hollow = unsaved, filled = saved.
  * On the Saved tab, items also show a trash icon for explicit deletion.
  * Clear all (header, visible only on Saved) wipes the whole list
    immediately, no confirmation.

Drag: grab anywhere on the header strip to move the window.
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import traceback
import webbrowser
import xml.etree.ElementTree as ET
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import webview

from freeda_app.runtime import prompts
from freeda_app.runtime import cache
from freeda_app.runtime.local_qwen_client import APIError, LocalLMClient

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 480
WINDOW_HEIGHT = 740
REFRESH_SECONDS = 30 * 60
MAX_PER_CATEGORY = 6
SUMMARY_MAX_CHARS = 240
SAVED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved.json")

SYSTEM_PROMPT = prompts.get("widget.news.terse")

USER_AGENT = "Mozilla/5.0 (Macintosh) NewsWidget/1.0"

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

# ---------------------------------------------------------------------------
# Singletons
# ---------------------------------------------------------------------------
client = LocalLMClient()
CACHE = cache.load()
busy_lock = threading.Lock()
busy = False
_started = False


def _load_list(path: str) -> List[Dict[str, str]]:
    if os.path.exists(path):
        try:
            with open(path) as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except (OSError, json.JSONDecodeError):
            pass
    return []


def _save_list(path: str, items: List[Dict[str, str]]) -> None:
    try:
        with open(path, "w") as f:
            json.dump(items, f, indent=2)
    except OSError:
        pass


SAVED: List[Dict[str, str]] = _load_list(SAVED_PATH)


def _is_thinking_leak(value: str) -> bool:
    return value.lstrip().lower().startswith(("thinking process", "<think>"))


_bad_keys = [k for k, v in CACHE.items() if _is_thinking_leak(v) or len(v) > 600]
for _k in _bad_keys:
    del CACHE[_k]
if _bad_keys:
    cache.save(CACHE)

# ---------------------------------------------------------------------------
# HTML / CSS
# ---------------------------------------------------------------------------
CSS = """
:root {
  --card: rgba(255,255,255,.045);
  --line: rgba(90, 140, 230, .22);
  --line-hi: rgba(120, 180, 255, .5);
  --text: #eaf1ff;
  --dim: #8ea0c4;
  --accent: #8ab4ff;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 12.5px; font-weight: 400;
  overflow: hidden;
  user-select: none; -webkit-user-select: none;
}
#wrap {
  height: 100vh;
  display: flex; flex-direction: column;
  background: radial-gradient(120% 90% at 20% 0%, rgba(16,26,54,.85) 0%, rgba(7,11,24,.88) 60%);
  border-radius: 18px;
  border: 1px solid rgba(80,130,220,.28);
  box-shadow: 0 0 24px rgba(30,90,200,.18), inset 0 0 0 1px rgba(255,255,255,.02);
  backdrop-filter: blur(14px);
  overflow: hidden;
}
#head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 16px 6px 16px;
  -webkit-app-region: drag;
  cursor: grab;
}
#head:active { cursor: grabbing; }
#head h1 { margin: 0; font-size: 13px; font-weight: 400; letter-spacing: .02em; }
#sub { margin-top: 2px; font-size: 10.5px; color: var(--dim); }
.btns { display: flex; gap: 6px; -webkit-app-region: no-drag; align-items: center; }
.iconbtn {
  background: transparent; color: var(--dim); border: 1px solid var(--line);
  border-radius: 6px; height: 24px; min-width: 24px; padding: 0 8px; cursor: pointer;
  font-size: 11px; display: inline-flex; align-items: center; justify-content: center;
  font-family: inherit;
}
.iconbtn:hover { color: #fff; border-color: var(--line-hi); background: rgba(138,180,255,.12); }
#refresh:disabled { cursor: default; color: var(--accent); }
#clearall[hidden] { display: none; }
#ricon { display: inline-block; font-size: 13px; line-height: 1; }
#refresh.spin #ricon { animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

#tabs {
  display: flex; gap: 6px;
  padding: 4px 16px 8px 16px;
  border-bottom: 1px solid var(--line);
  flex-wrap: wrap;
}
.tab {
  -webkit-app-region: no-drag;
  background: transparent; border: 1px solid transparent;
  color: var(--dim); font-family: inherit; font-size: 11.5px;
  padding: 4px 12px; border-radius: 999px; cursor: pointer;
  transition: all .15s;
}
.tab:hover { color: var(--text); }
.tab.on {
  color: var(--text);
  background: rgba(138,180,255,.1);
  border-color: rgba(138,180,255,.35);
  box-shadow: 0 0 10px rgba(90,150,255,.15);
}

#subtabs {
  display: flex; flex-wrap: wrap; gap: 4px;
  padding: 8px 16px 8px 16px;
  border-bottom: 1px solid var(--line);
}
#subtabs[hidden] { display: none; }
.subtab {
  -webkit-app-region: no-drag;
  background: transparent; border: 1px solid var(--line);
  color: var(--dim); font-family: inherit; font-size: 10.5px;
  padding: 3px 9px; border-radius: 999px; cursor: pointer;
  transition: all .15s;
}
.subtab:hover { color: var(--text); border-color: var(--line-hi); }
.subtab.on {
  color: var(--text);
  background: rgba(138,180,255,.1);
  border-color: rgba(138,180,255,.4);
}

#status-bar {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 16px; font-size: 10.5px; color: var(--dim);
  border-bottom: 1px solid var(--line);
}
#status-bar .grow { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

#feed {
  flex: 1; overflow-y: auto; overflow-x: hidden;
  padding: 8px 12px 14px 12px;
}
#feed::-webkit-scrollbar { width: 5px; }
#feed::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }

.item {
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 12px; margin-bottom: 8px;
  word-wrap: break-word; overflow-wrap: anywhere;
  transition: border-color .15s;
}
.item:hover { border-color: var(--line-hi); }
.item .row1 { display: flex; align-items: flex-start; gap: 8px; margin-bottom: 5px; }
.item .idx {
  color: var(--accent); font-size: 10px;
  background: rgba(138,180,255,.1); padding: 1px 6px; border-radius: 4px;
  flex: none;
}
.item .title {
  -webkit-app-region: no-drag;
  color: var(--text); line-height: 1.35;
  text-decoration: none; cursor: pointer; flex: 1;
}
.item .title:hover { text-decoration: underline; }
.item .actions { display: flex; gap: 4px; flex: none; }
.item .actbtn {
  -webkit-app-region: no-drag;
  background: transparent; border: none; cursor: pointer;
  color: var(--dim); padding: 0 2px; flex: none;
  display: inline-flex; align-items: center; justify-content: center;
}
.item .actbtn svg { width: 15px; height: 15px; }
.item .actbtn.save svg { fill: none; stroke: currentColor; stroke-width: 1.6; }
.item .actbtn.save:hover { color: var(--accent); }
.item .actbtn.save.on { color: var(--accent); }
.item .actbtn.save.on svg { fill: var(--accent); stroke: var(--accent); }
.item .actbtn.del svg { fill: none; stroke: currentColor; stroke-width: 1.6; }
.item .actbtn.del:hover { color: var(--accent); }

.item .summary {
  margin-top: 4px; color: var(--dim); line-height: 1.45;
  font-size: 11.5px;
}
.item .src {
  margin-top: 5px; font-size: 10px; color: var(--dim);
  letter-spacing: .06em; text-transform: uppercase;
}

.empty {
  text-align: center; color: var(--dim); padding: 40px 20px; font-size: 12px;
  line-height: 1.5;
}
"""

RIBBON_SVG = (
    '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M6 3h12a1 1 0 0 1 1 1v17l-7-4-7 4V4a1 1 0 0 1 1-1z"/>'
    '</svg>'
)
TRASH_SVG = (
    '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M6 7l1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13"/>'
    '</svg>'
)


def _item_html(i: int, article: Dict[str, str], is_saved: bool, on_saved_tab: bool) -> str:
    title = html.escape(article.get("title", ""))
    summary = html.escape(article.get("summary", "")).replace("\n", "<br>")
    source = html.escape(article.get("source", ""))
    safe_link = json.dumps(article.get("link", ""))

    ribbon_cls = "actbtn save on" if is_saved else "actbtn save"
    ribbon_btn = (
        f'<button class="{ribbon_cls}" title="{"Unsave" if is_saved else "Save"}" '
        f'onclick=\'toggleSave({safe_link}); return false;\'>{RIBBON_SVG}</button>'
    )
    trash_btn = (
        f'<button class="actbtn del" title="Delete" '
        f'onclick=\'deleteSaved({safe_link}); return false;\'>{TRASH_SVG}</button>'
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


def render_page(items: List[Dict[str, str]], status: str,
                active_tab: str, active_sub: str, busy_now: bool) -> str:
    saved_links = {s.get("link") for s in SAVED}
    on_saved_tab = (active_tab == "saved")

    rows = []
    if not items:
        rows.append('<div class="empty">Nothing here yet.</div>')
    else:
        for i, a in enumerate(items, 1):
            rows.append(_item_html(i, a, a.get("link") in saved_links, on_saved_tab))

    tabs_html = ""
    for t in ("local", "international", "favourites", "saved"):
        cls = "tab on" if t == active_tab else "tab"
        label = t.capitalize()
        tabs_html += f'<button class="{cls}" onclick="setTab(\'{t}\')">{label}</button>'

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
<html><head><meta charset="utf-8"><style>{CSS}</style></head>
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
      <button class="iconbtn" onclick="doClose()" title="Close"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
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
function doClose()   {{ pywebview.api.close(); }}
function doClearAll() {{ pywebview.api.clear_saved(); }}
function setTab(t)   {{ pywebview.api.set_tab(t); }}
function setSub(s)   {{ pywebview.api.set_sub(s); }}
function toggleSave(url) {{ pywebview.api.toggle_save(url); }}
function deleteSaved(url) {{ pywebview.api.delete_saved(url); }}
</script>
</body></html>"""


# ---------------------------------------------------------------------------
# RSS parsing
# ---------------------------------------------------------------------------
def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def fetch_feed(url: str, limit: int = MAX_PER_CATEGORY) -> List[Dict[str, str]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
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


# ---------------------------------------------------------------------------
# Summarization
# ---------------------------------------------------------------------------
def summarize(title: str, excerpt: str, link: str) -> str:
    cached = CACHE.get(link)
    if cached and not cached.startswith("("):
        return cached

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Title: {title}\n"
                f"Excerpt: {excerpt}\n\n"
                "Two-sentence summary:"
            ),
        },
    ]
    try:
        chat = getattr(client, "chat_no_think", None) or client.chat
        # News summaries are background work: pin them to the utility tier so
        # they never consume the chat-mode tier the user chose.
        result = chat(messages, tier="utility")
        choice = result["choices"][0]
        text = (choice["message"].get("content") or "").strip()
        if not text or _is_thinking_leak(text):
            fallback = excerpt[:SUMMARY_MAX_CHARS]
            return fallback or "(no summary)"
    except (APIError, KeyError, IndexError, TypeError) as exc:
        return f"(Qwen unavailable: {exc})"

    if not text.startswith("("):
        CACHE[link] = text
        cache.save(CACHE)
    return text


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
def _default_feeds(tab: str, sub: str) -> List[Tuple[str, str]]:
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


def _fetch_and_summarize(tab: str, sub: str) -> List[Dict[str, str]]:
    if tab == "saved":
        return list(SAVED)
    if tab == "favourites" and sub != "TechCrunch":
        return []

    results: List[Dict[str, str]] = []
    for source_label, url in _default_feeds(tab, sub):
        try:
            raw_items = fetch_feed(url, MAX_PER_CATEGORY)
        except Exception as exc:
            print(f"[news] feed failed {url}: {exc}", flush=True)
            continue
        for item in raw_items:
            summary = summarize(item["title"], item["summary"], item["link"])
            results.append({
                "title": item["title"],
                "link": item["link"],
                "summary": summary,
                "source": source_label,
            })
    return results


# ---------------------------------------------------------------------------
# JS API
# ---------------------------------------------------------------------------
class Api:
    def __init__(self) -> None:
        self.window: Optional[webview.Window] = None

    def bind(self, window: webview.Window) -> None:
        self.window = window

    def open_link(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def refresh(self) -> None:
        start_refresh()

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
        start_refresh()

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
            start_refresh()

    def toggle_save(self, url: str) -> None:
        global SAVED
        existing = next((s for s in SAVED if s.get("link") == url), None)
        if existing:
            SAVED = [s for s in SAVED if s.get("link") != url]
        else:
            item = current_items_by_link.get(url)
            if item:
                SAVED.append({
                    "title": item.get("title", ""),
                    "link": url,
                    "summary": item.get("summary", ""),
                    "source": item.get("source", ""),
                })
        _save_list(SAVED_PATH, SAVED)
        _render(items_cache, _status_cache)

    def delete_saved(self, url: str) -> None:
        global SAVED
        before = len(SAVED)
        SAVED = [s for s in SAVED if s.get("link") != url]
        if len(SAVED) != before:
            _save_list(SAVED_PATH, SAVED)
            _render(items_cache, _status_cache)

    def clear_saved(self) -> None:
        global SAVED
        SAVED = []
        _save_list(SAVED_PATH, SAVED)
        _render(items_cache, _status_cache)

    def close(self) -> None:
        if self.window is not None:
            self.window.destroy()


api = Api()
window: Optional[webview.Window] = None

active_tab = "local"
active_sub = LOCAL_FEEDS[0][0]

current_items_by_link: Dict[str, Dict[str, str]] = {}
items_cache: List[Dict[str, str]] = []
_status_cache = "Starting…"


# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------
def _render(items: List[Dict[str, str]], status: str) -> None:
    global items_cache, _status_cache, current_items_by_link
    items_cache = items
    _status_cache = status
    current_items_by_link = {i["link"]: i for i in items}
    if window is None:
        return
    try:
        window.load_html(render_page(
            items, status, active_tab, active_sub, busy_now=busy
        ))
    except Exception:
        traceback.print_exc()


def _set_refreshing(on: bool) -> None:
    if window is None:
        return
    try:
        window.evaluate_js(f"setRefreshing({'true' if on else 'false'})")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------
def fetch_worker() -> None:
    global busy
    try:
        tab, sub = active_tab, active_sub
        items = _fetch_and_summarize(tab, sub)
        status = f"Updated {time.strftime('%H:%M')} · {len(items)} stories"
        with busy_lock:
            busy = False
        _render(items, status)
    except BaseException as exc:
        traceback.print_exc()
        with busy_lock:
            busy = False
        _render(items_cache, f"Refresh failed: {type(exc).__name__}: {exc}")


def start_refresh() -> None:
    global busy
    with busy_lock:
        if busy:
            return
        busy = True
    _set_refreshing(True)
    _render(items_cache, "Fetching feeds and summarizing…")
    threading.Thread(target=fetch_worker, daemon=True).start()


def _periodic_loop() -> None:
    while True:
        time.sleep(REFRESH_SECONDS)
        start_refresh()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    global window
    window = webview.create_window(
        "News",
        html=render_page([], "Starting…", active_tab, active_sub, busy_now=False),
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,
        on_top=True,
        transparent=True,
        resizable=True,
        background_color="#05070d",
        js_api=api,
    )
    api.bind(window)

    def on_loaded() -> None:
        global _started
        if _started:
            return
        _started = True
        start_refresh()
        threading.Thread(target=_periodic_loop, daemon=True).start()

    window.events.loaded += on_loaded
    webview.start(debug=False)


if __name__ == "__main__":
    main()
