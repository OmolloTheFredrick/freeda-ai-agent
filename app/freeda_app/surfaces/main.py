"""TechCrunch + local Qwen — frameless splash-style desktop widget (pywebview).

Fetches the latest TechCrunch stories, summarizes each with a locally-running
Qwen model via LM Studio's OpenAI-compatible API, and renders them in a small
borderless always-on-top window. Summaries are cached by URL to avoid
re-inference.
"""
from __future__ import annotations

import html
import json
import threading
import time
import traceback
import webbrowser
from typing import List, Tuple

import webview

from freeda_app.runtime import prompts
from freeda_app.runtime import cache
from freeda_app.runtime.local_qwen_client import APIError, LocalLMClient
from freeda_app.integrations.rss import Article, fetch_techcrunch

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 360
WINDOW_HEIGHT = 540
REFRESH_SECONDS = 30 * 60
ARTICLE_COUNT = 5
SUMMARY_MAX_CHARS = 240

SYSTEM_PROMPT = prompts.get("widget.news.tech_terse")

# ---------------------------------------------------------------------------
# Singletons
# ---------------------------------------------------------------------------
client = LocalLMClient()
CACHE = cache.load()
busy_lock = threading.Lock()
busy = False
_started = False  # guards the one-time startup (the page "loaded" event fires
                  # again every time we call load_html)


def _is_thinking_leak(value: str) -> bool:
    return value.lstrip().lower().startswith(("thinking process", "<think>"))


# Purge chain-of-thought text that earlier runs cached by mistake.
_bad_keys = [k for k, v in CACHE.items() if _is_thinking_leak(v) or len(v) > 600]
for _k in _bad_keys:
    del CACHE[_k]
if _bad_keys:
    cache.save(CACHE)
    print(f"[cache] purged {len(_bad_keys)} bad entries", flush=True)


# ---------------------------------------------------------------------------
# HTML / CSS
# ---------------------------------------------------------------------------
CSS = """
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0;
  width: 100%; height: 100%;
  background: #0f1115; color: #e6e8ec;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 12px;
  overflow: hidden;
  user-select: none;
  -webkit-user-select: none;
}
#wrap { display: flex; flex-direction: column; height: 100vh; }

#header {
  -webkit-app-region: drag;
  padding: 10px 12px 8px 12px;
  border-bottom: 1px solid #1e2230;
  background: #12151c;
}
#header h1 {
  margin: 0; font-size: 12px; letter-spacing: 0.08em;
  font-weight: 600; color: #8ab4ff;
  text-transform: uppercase;
}
#header p {
  margin: 2px 0 0 0; font-size: 10.5px; color: #6d7387;
}

#statusbar {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 10px;
  background: #0c0f15;
  border-bottom: 1px solid #1a1e29;
  font-size: 10.5px; color: #8c93a8;
}
#statusbar .grow { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

button, .btn {
  -webkit-app-region: no-drag;
  background: #1d2333; color: #cfd6e6;
  border: 1px solid #2c3346; border-radius: 4px;
  font-size: 10.5px; padding: 3px 8px;
  cursor: pointer;
}
button:hover, .btn:hover { background: #27304a; }
button:active, .btn:active { background: #161c28; }
button:disabled { opacity: 0.5; cursor: default; }

#feed {
  flex: 1 1 auto;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 6px 10px 14px 10px;
  scrollbar-width: thin;
  scrollbar-color: #2a3146 transparent;
}
#feed::-webkit-scrollbar { width: 6px; }
#feed::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }
#feed::-webkit-scrollbar-track { background: transparent; }

.item {
  padding: 8px 2px 10px 2px;
  border-bottom: 1px solid #1a1e29;
  word-wrap: break-word;
  overflow-wrap: anywhere;
}
.item:last-child { border-bottom: none; }
.item .idx {
  display: inline-block; min-width: 14px;
  color: #5f6780; font-weight: 600;
}
.item .title {
  -webkit-app-region: no-drag;
  color: #cfe0ff; font-weight: 600; line-height: 1.35;
  text-decoration: none;
  cursor: pointer;
}
.item .title:hover { color: #ffffff; text-decoration: underline; }
.item .summary {
  margin-top: 4px; color: #a8afc1; line-height: 1.4;
  font-size: 11px;
}
.item .pending { color: #5f6780; font-style: italic; }
"""


def render_page(items: List[Tuple[Article, str]], status: str, busy_now: bool = False) -> str:
    """Build the full HTML for the window from the current item list."""
    rows: List[str] = []
    if not items:
        rows.append(
            '<div class="item"><div class="summary pending">'
            "Fetching TechCrunch and preparing summaries…</div></div>"
        )
    else:
        for i, (article, summary) in enumerate(items, 1):
            title = html.escape(article.title)
            link = html.escape(article.link, quote=True)
            summary_html = html.escape(summary).replace("\n", "<br>")
            rows.append(
                f'<div class="item">'
                f'<div><span class="idx">{i}.</span> '
                f'<a class="title" href="#" '
                f'onclick="openLink(\'{link}\'); return false;">{title}</a></div>'
                f'<div class="summary">{summary_html}</div>'
                f"</div>"
            )

    btn_attrs = " disabled" if busy_now else ""
    btn_label = "Refreshing…" if busy_now else "Refresh"

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>{CSS}</style></head>
<body>
<div id="wrap">
  <div id="header">
    <h1>TechCrunch / Local AI</h1>
    <p>Latest stories, summarized locally by Qwen</p>
  </div>
  <div id="statusbar">
    <div class="grow" id="status">{html.escape(status)}</div>
    <button id="refreshBtn" onclick="doRefresh()"{btn_attrs}>{btn_label}</button>
    <button onclick="doClose()" title="Close"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
  </div>
  <div id="feed">
    {''.join(rows)}
  </div>
</div>
<script>
  function openLink(url) {{ pywebview.api.open_link(url); }}
  function doRefresh() {{ pywebview.api.refresh(); }}
  function doClose()   {{ pywebview.api.close(); }}
  function setStatus(text) {{
    const el = document.getElementById('status');
    if (el) el.textContent = text;
  }}
  function setRefreshing(on) {{
    const b = document.getElementById('refreshBtn');
    if (!b) return;
    b.disabled = on;
    b.textContent = on ? 'Refreshing…' : 'Refresh';
  }}
</script>
</body></html>"""


# ---------------------------------------------------------------------------
# JS API exposed to the page
# ---------------------------------------------------------------------------
class Api:
    def __init__(self) -> None:
        self.window: webview.Window | None = None

    def bind(self, window: webview.Window) -> None:
        self.window = window

    def open_link(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def refresh(self) -> None:
        start_refresh()

    def close(self) -> None:
        if self.window is not None:
            self.window.destroy()


api = Api()
window: webview.Window | None = None


# ---------------------------------------------------------------------------
# Summarization
# ---------------------------------------------------------------------------
def summarize(article: Article) -> str:
    """Return a two-sentence summary, using the local cache when possible."""
    cached = CACHE.get(article.link)
    if cached and not cached.startswith("("):
        return cached

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Title: {article.title}\n"
                f"Excerpt: {article.summary}\n\n"
                "Two-sentence summary:"
            ),
        },
    ]

    print(f"[summarize] calling Qwen for: {article.title[:50]}", flush=True)
    try:
        # chat_no_think pre-fills an empty <think></think> block so the model
        # answers immediately, whatever LM Studio's template does.
        result = client.chat_no_think(messages)
        choice = result["choices"][0]
        text = (choice["message"].get("content") or "").strip()

        if not text or _is_thinking_leak(text):
            print(
                f"[summarize] UNUSABLE. finish={choice.get('finish_reason')} "
                f"usage={result.get('usage')} text={text[:80]!r}",
                flush=True,
            )
            fallback = article.summary.strip()[:SUMMARY_MAX_CHARS]
            if not fallback:
                raise APIError("Empty response from model")
            return fallback  # shown, but not cached
    except (APIError, KeyError, IndexError, TypeError) as exc:
        print(f"[summarize] Qwen failed: {exc}", flush=True)
        return f"(Qwen unavailable: {exc})"

    if not text.startswith("("):
        CACHE[article.link] = text
        cache.save(CACHE)
    return text


# ---------------------------------------------------------------------------
# UI updates — pywebview's load_html / evaluate_js are safe to call from
# worker threads (it marshals them to the GUI thread itself).
# ---------------------------------------------------------------------------
def _set_status(text: str) -> None:
    if window is None:
        return
    try:
        window.evaluate_js(f"setStatus({json.dumps(text)})")
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def _set_refreshing(on: bool) -> None:
    if window is None:
        return
    try:
        window.evaluate_js(f"setRefreshing({'true' if on else 'false'})")
    except Exception:  # noqa: BLE001
        traceback.print_exc()


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------
def fetch_worker() -> None:
    global busy
    print("[worker] started", flush=True)
    try:
        print("[worker] fetching RSS…", flush=True)
        articles = fetch_techcrunch(limit=ARTICLE_COUNT)
        print(f"[worker] RSS returned {len(articles)} articles", flush=True)
        if not articles:
            raise RuntimeError("RSS feed returned no items")

        items: List[Tuple[Article, str]] = []
        for i, article in enumerate(articles, 1):
            print(f"[worker] {i}/{len(articles)}: {article.title[:60]}", flush=True)
            items.append((article, summarize(article)))

        status = f"Updated {time.strftime('%H:%M')} · {len(items)} stories"
        # Release the busy flag first so the freshly rendered button is correct.
        with busy_lock:
            busy = False
        if window is not None:
            # Full re-render carries the final status and an enabled button, so
            # there's no race with a follow-up evaluate_js while the page loads.
            window.load_html(render_page(items, status))
    except BaseException as exc:  # noqa: BLE001
        traceback.print_exc()
        with busy_lock:
            busy = False
        _set_status(f"Refresh failed: {type(exc).__name__}: {exc}")
        _set_refreshing(False)
    finally:
        print("[worker] finished", flush=True)


def start_refresh() -> None:
    global busy
    with busy_lock:
        if busy:
            _set_status("Refresh already in progress…")
            return
        busy = True
    _set_refreshing(True)
    _set_status("Fetching TechCrunch and preparing summaries…")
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
        "TechCrunch + Qwen",
        html=render_page([], "Starting…"),
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,       # we implement dragging via -webkit-app-region
        on_top=True,
        resizable=False,
        background_color="#0f1115",
        js_api=api,
    )
    api.bind(window)

    def on_loaded() -> None:
        # "loaded" fires on every load_html too — only start things once.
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