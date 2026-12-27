"""HTTP and page-scraping helpers for the media resolver.

Extracted from ``media_resolver`` — page title/image scraping, the retrying
HTTP getters and the query-carrying HLS rewrite. ``self`` stays the first
parameter of the former methods so the bodies are unchanged; the Resolver
class in the facade leaf keeps thin delegates.
"""
from __future__ import annotations

import html
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional




def _mp():
    import sys
    return sys.modules.get("freeda_app.surfaces.media_player") or sys.modules.get("media_player") or __import__("freeda_app.surfaces.media_player", fromlist=["x"])


def _mr():
    import sys
    return sys.modules.get("freeda_app.surfaces.media_resolver") or __import__("freeda_app.surfaces.media_resolver", fromlist=["x"])

def _page_title(page: str, suffixes: tuple = ()) -> str:
    """Read a human title from a provider page: og:title, then <title>, then
    <h1>. ``suffixes`` (e.g. ``" | Reelix"``) are trimmed from the end."""
    text = ""
    meta = re.search(r"<meta[^>]+og:title[^>]*>", page, re.I)
    if meta:
        content = re.search(r"content=[\"']([^\"']*)[\"']", meta.group(0), re.I)
        if content:
            text = content.group(1)
    if not text:
        match = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        if match:
            text = match.group(1)
    if not text:
        match = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S | re.I)
        if match:
            text = match.group(1)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
    for suffix in suffixes:
        if text.lower().endswith(suffix.lower()):
            text = text[: -len(suffix)].strip()
    if text.lower().startswith("watch "):
        text = text[6:].strip()
    return text

def _page_image(page: str) -> str:
    """Read og:image (the provider's backdrop/poster) from a page."""
    meta = re.search(r"<meta[^>]+og:image[^>]*>", page, re.I)
    if not meta:
        return ""
    content = re.search(r"content=[\"']([^\"']*)[\"']", meta.group(0), re.I)
    return html.unescape(content.group(1)).strip() if content else ""

def _http_get(self, url: str, timeout: float = 15.0, attempts: int = 3) -> str:
    """Fetch a provider page/API, retrying through transient CDN failures."""
    last: Optional[BaseException] = None
    for attempt in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": _mp().BROWSER_UA, "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt + 1 < attempts:
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(_mp()._clean_err(last) if last else "The provider did not respond.")

def _url_ok(self, url: str, attempts: int = 3) -> bool:
    """True when a stream URL answers a small ranged request.

    Provider playlists intermittently 404 for a moment while their CDN
    catches up, so probe more than once before giving up on a quality.
    """
    if not url:
        return False
    for attempt in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": _mp().BROWSER_UA, "Accept": "*/*",
                "Range": "bytes=0-1023",
            })
            with urllib.request.urlopen(req, timeout=10) as resp:
                resp.read(1024)
                if int(getattr(resp, "status", 200)) < 400:
                    return True
        except Exception:  # noqa: BLE001  -- a probe must never break playback
            pass
        if attempt + 1 < attempts:
            time.sleep(0.35 * (attempt + 1))
    return False

def _carry_query(master: str, formats: List[Dict[str, Any]]) -> None:
    """Copy the master's query (the provider ``api_key``) onto every variant
    playlist. yt-dlp resolves the master's relative URIs without the query,
    and this CDN 404s a variant whose key is missing (often only on the
    first request, which makes playback look randomly broken)."""
    query = urllib.parse.urlsplit(master).query
    if not query or "api_key=" not in query:
        return
    for f in formats:
        url = f.get("url") or ""
        if not url or "api_key=" in url:
            continue
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme in ("http", "https") and parsed.path.lower().endswith(".m3u8"):
            f["url"] = urllib.parse.urlunsplit(parsed._replace(query=query))

