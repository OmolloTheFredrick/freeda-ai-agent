"""Freeda's widget data layer: news, weather, jira and system fetching/parsing.

Extracted from ``freeda`` — the pure data families (feed fetching and
summarising, weather parsing, jira detail fetching, news page rendering).
Constants, caches and window state stay owned by the facade; access goes
through ``_facade()`` so test monkeypatching keeps working.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.freeda") or sys.modules.get("freeda")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.freeda", fromlist=["x"])


def _save_news_saved() -> None:
    try:
        with open(_facade().NEWS_SAVED_PATH, "w") as f:
            json.dump(_facade().NEWS_SAVED, f, indent=2)
    except OSError:
        pass


def _is_thinking_leak(value: str) -> bool:
    return value.lstrip().lower().startswith(("thinking process", "<think>"))


def _news_item_html(i: int, article: Dict[str, str], is_saved: bool, on_saved_tab: bool) -> str:
    title = html.escape(article.get("title", ""))
    summary = html.escape(article.get("summary", "")).replace("\n", "<br>")
    source = html.escape(article.get("source", ""))
    safe_link = json.dumps(article.get("link", ""))

    ribbon_cls = "actbtn save on" if is_saved else "actbtn save"
    ribbon_btn = (
        f'<button class="{ribbon_cls}" title="{"Unsave" if is_saved else "Save"}" '
        f'onclick=\'toggleSave({safe_link}); return false;\'>{_facade().NEWS_RIBBON_SVG}</button>'
    )
    trash_btn = (
        f'<button class="actbtn del" title="Delete" '
        f'onclick=\'deleteSaved({safe_link}); return false;\'>{_facade().NEWS_TRASH_SVG}</button>'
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
    saved_links = {s.get("link") for s in _facade().NEWS_SAVED}
    on_saved_tab = (active_tab == "saved")

    rows = []
    if not items:
        rows.append('<div class="empty">Nothing here yet.</div>')
    else:
        for i, a in enumerate(items, 1):
            rows.append(_facade()._news_item_html(i, a, a.get("link") in saved_links, on_saved_tab))

    tabs_html = ""
    for t in ("local", "international", "favourites", "saved"):
        cls = "tab on" if t == active_tab else "tab"
        tabs_html += f'<button class="{cls}" onclick="setTab(\'{t}\')">{t.capitalize()}</button>'

    subs_html = ""
    subs_visible = True
    if active_tab == "local":
        for name, _url in _facade().LOCAL_FEEDS:
            cls = "subtab on" if name == active_sub else "subtab"
            subs_html += f'<button class="{cls}" onclick="setSub(\'{name}\')">{name}</button>'
    elif active_tab == "international":
        for name, _url in _facade().INTL_BBC_FEEDS:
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
<html><head><meta charset="utf-8"><style>{_facade().NEWS_CSS}</style></head>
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
function doClose()   {{ pywebview.api.close_all(); }}
function doClearAll() {{ pywebview.api.clear_saved(); }}
function setTab(t)   {{ pywebview.api.set_tab(t); }}
function setSub(s)   {{ pywebview.api.set_sub(s); }}
function toggleSave(url) {{ pywebview.api.toggle_save(url); }}
function deleteSaved(url) {{ pywebview.api.delete_saved(url); }}
</script>
</body></html>"""


def _read_top_processes(n: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    """The panel shows four rows per ranking; the tool picks its own count."""
    return _facade()._sysinfo.read_top_processes(n)


def _jira_build_jql(user_jql: str) -> str:
    parts = re.split(r"\border\s+by\b", user_jql or "", maxsplit=1, flags=re.IGNORECASE)
    extra = parts[0].strip()
    order = f"ORDER BY {parts[1].strip()}" if len(parts) > 1 and parts[1].strip() else _facade().JIRA_DEFAULT_ORDER
    where = _facade().JIRA_REQUIRED_CLAUSES + (f" AND ({extra})" if extra else "")
    return f"{where} {order}"


def _jira_filter_primary(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    primary = [i for i in issues if (i.get("type") or "").strip().lower() in _facade().JIRA_PRIMARY_TYPES]
    return primary if primary else issues


def _jira_sort_priority(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def rank(i: Dict[str, Any]) -> int:
        return _facade().JIRA_PRIORITY_RANK.get((i.get("priority") or "").strip().lower(), 5)
    return sorted(issues, key=rank)


def _jira_base_url() -> str:
    value = ""
    for name in _facade()._JIRA_BASE_URL_ENV:
        value = os.environ.get(name, "").strip()
        if value:
            break
    if not value:
        for attr in _facade()._JIRA_BASE_URL_ATTR:
            candidate = getattr(_facade().jira_client, attr, "")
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
        return "".join(_facade()._jira_adf_to_text(n) for n in node)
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
            body = _facade()._jira_adf_to_text(item).strip().replace("\n", "\n   ")
            lines.append(prefix + body)
        return "\n".join(lines) + "\n\n"
    if kind == "codeBlock":
        return _facade()._jira_adf_to_text(content).strip("\n") + "\n\n"
    if kind == "table":
        return "".join(_facade()._jira_adf_to_text(row) for row in content) + "\n"
    if kind == "tableRow":
        cells = [_facade()._jira_adf_to_text(c).strip().replace("\n", " ") for c in content]
        return " | ".join(cells) + "\n"
    if kind in ("paragraph", "heading"):
        return _facade()._jira_adf_to_text(content) + "\n\n"
    if kind == "blockquote":
        quoted = _facade()._jira_adf_to_text(content).strip().replace("\n", "\n> ")
        return "> " + quoted + "\n\n"
    return _facade()._jira_adf_to_text(content)


def _jira_clean_text(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > _facade()._JIRA_MAX_TEXT:
        text = text[:_facade()._JIRA_MAX_TEXT].rstrip() + "\n… (truncated)"
    return text


def _jira_fetch_details(key: str) -> Dict[str, Any]:
    if not _facade()._JIRA_KEY_RE.fullmatch(key or ""):
        raise ValueError(f"Invalid issue key: {key!r}")
    email = os.environ.get("JIRA_EMAIL", "")
    token = os.environ.get("JIRA_TOKEN", "")
    if not email or not token:
        raise PermissionError("JIRA_EMAIL / JIRA_TOKEN are not set")
    url = f"{_facade()._jira_base_url()}/rest/api/3/issue/{key}?fields=description,comment"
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
        "description": _facade()._jira_clean_text(_facade()._jira_adf_to_text(fields.get("description"))),
        "comment": (
            {
                "author": (last.get("author") or {}).get("displayName", "Unknown"),
                "created": last.get("created", ""),
                "body": _facade()._jira_clean_text(_facade()._jira_adf_to_text(last.get("body"))),
            }
            if last else None
        ),
        "error": None,
    }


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
        "loc": _facade().LOCATION_NAME,
        "updated": time.strftime("%H:%M"),
    }


def fetch_weather() -> Dict[str, Any]:
    query = urllib.parse.urlencode({
        "latitude": _facade().LATITUDE, "longitude": _facade().LONGITUDE,
        "current": "temperature_2m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "temperature_unit": _facade().UNITS, "timezone": "auto", "forecast_days": 1,
    })
    request = urllib.request.Request(
        f"https://api.open-meteo.com/v1/forecast?{query}",
        headers={"Accept": "application/json", "User-Agent": "freeda-widget"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        return _facade()._parse_weather(data)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def fetch_feed(url: str, limit: int = 0) -> List[Dict[str, str]]:
    limit = limit or _facade().NEWS_MAX_PER_CATEGORY
    req = urllib.request.Request(url, headers={"User-Agent": _facade().NEWS_USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    items: List[Dict[str, str]] = []
    for item in root.findall(".//item")[:limit]:
        title = _facade()._strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        desc = _facade()._strip_html(item.findtext("description") or "")
        if title and link:
            items.append({"title": title, "link": link, "summary": desc})
    return items


def summarize_news(title: str, excerpt: str, link: str) -> str:
    cached = _facade().CACHE.get(link)
    if cached and not cached.startswith("("):
        return cached
    messages = [
        {"role": "system", "content": _facade().NEWS_SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"Title: {title}\nExcerpt: {excerpt}\n\nTwo-sentence summary:"
        )},
    ]
    if _facade()._client is None:
        return excerpt[:_facade().NEWS_SUMMARY_MAX_CHARS] or "(no summary)"
    try:
        chat = getattr(_facade()._client, "chat_no_think", None) or _facade()._client.chat
        result = chat(messages)
        choice = result["choices"][0]
        text = (choice["message"].get("content") or "").strip()
        if not text or _facade()._is_thinking_leak(text):
            return excerpt[:_facade().NEWS_SUMMARY_MAX_CHARS] or "(no summary)"
    except (_facade().APIError, KeyError, IndexError, TypeError) as exc:
        return f"(Qwen unavailable: {exc})"
    if not text.startswith("("):
        _facade().CACHE[link] = text
        _facade().cache.save(_facade().CACHE)
    return text


def _news_default_feeds(tab: str, sub: str) -> List[Tuple[str, str]]:
    if tab == "local":
        for name, url in _facade().LOCAL_FEEDS:
            if name == sub:
                return [(f"Standard · {name}", url)]
        return [("Standard · Headlines", _facade().LOCAL_FEEDS[0][1])]
    if tab == "international":
        for name, url in _facade().INTL_BBC_FEEDS:
            if name == sub:
                return [(f"BBC · {name}", url)]
        return [("BBC · World", _facade().INTL_BBC_FEEDS[0][1])]
    if tab == "favourites":
        if sub == "TechCrunch":
            return [("TechCrunch", _facade().FAV_TECHCRUNCH[1])]
        return []
    return []


def _news_fetch_and_summarize(tab: str, sub: str) -> List[Dict[str, str]]:
    if tab == "saved":
        return list(_facade().NEWS_SAVED)
    if tab == "favourites" and sub != "TechCrunch":
        return []
    results: List[Dict[str, str]] = []
    for source_label, url in _facade()._news_default_feeds(tab, sub):
        try:
            raw_items = _facade().fetch_feed(url, _facade().NEWS_MAX_PER_CATEGORY)
        except Exception as exc:
            print(f"[news] feed failed {url}: {exc}", flush=True)
            continue
        for item in raw_items:
            summary = _facade().summarize_news(item["title"], item["summary"], item["link"])
            results.append({
                "title": item["title"], "link": item["link"],
                "summary": summary, "source": source_label,
            })
    return results

