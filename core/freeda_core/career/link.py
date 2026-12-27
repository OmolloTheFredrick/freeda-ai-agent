"""A single job-posting URL in, one scored posting out (CA6 link paste).

Plain HTTP first (browser UA), pulling the title/company/location from a
JSON-LD ``JobPosting`` when the page has one, then ``og:`` / ``<title>``
fallbacks. A short text snippet rides along so the scorer sees the description.
When the plain fetch is blocked, it falls back to the existing Exa fetch tool.
Missing fields stay empty — nothing is guessed.
"""
from __future__ import annotations

import html as _html
import json
import re
import urllib.request
from typing import Any

_USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/120 Safari/537.36")
_AT = re.compile(r"\bat\s+(.+?)\s*$", re.I)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _clean(value: Any, limit: int = 200) -> str:
    return _WS.sub(" ", _html.unescape(_TAG.sub(" ", str(value or "")))).strip()[:limit]


def _looks_like_place(text: str) -> bool:
    text = str(text or "").strip()
    return bool(text) and len(text) <= 60 and len(text.split()) <= 5 and "." not in text


def _clean_company(name: str) -> str:
    """Tidy a board token: "Canonical_managed_posts" -> "Canonical"."""
    cleaned = re.sub(r"[_\s]*managed[_\s]*posts\s*$", "", str(name or ""), flags=re.I)
    return _clean(cleaned.replace("_", " ").strip(" -–—"), 120)


def _meta(html: str, prop: str) -> str:
    match = re.search(
        rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\'](.*?)["\']',
        html, re.S | re.I)
    return _html.unescape(match.group(1)).strip() if match else ""


def extract(url: str, html: str) -> dict[str, Any]:
    """Posting fields from a page's HTML (JSON-LD first, then og:/<title>)."""
    title = company = location = description = ""
    for raw in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                          html, re.S | re.I):
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        for item in (data if isinstance(data, list) else [data]):
            if not (isinstance(item, dict)
                    and str(item.get("@type", "")).lower() == "jobposting"):
                continue
            title = str(item.get("title") or "")
            org = item.get("hiringOrganization") or {}
            company = str(org.get("name") if isinstance(org, dict) else org or "")
            loc = item.get("jobLocation") or {}
            address = (loc.get("address") if isinstance(loc, dict) else {}) or {}
            location = str(address.get("addressLocality") or "")
            description = _clean(item.get("description") or "", 4000)
            break
        if title:
            break

    title_tag = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    page_title = _clean(title_tag.group(1)) if title_tag else ""
    if not title:
        title = _meta(html, "og:title") or page_title
    if not company:
        tail = _AT.search(page_title) or _AT.search(_meta(html, "og:title"))
        company = tail.group(1).strip() if tail else _meta(html, "og:site_name")
    if not location:
        desc = _meta(html, "og:description")
        if _looks_like_place(desc):
            location = desc
    if not description:
        body = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
        description = _clean(body, 4000)

    return {"url": url, "title": _clean(title), "company": _clean_company(company),
            "location": _clean(location, 80), "snippet": description, "source": "link"}


def fetch(url: str, *, timeout: float = 20.0) -> dict[str, Any]:
    """Fetch a posting page over plain HTTP. Raises on failure."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT,
                                                    "Accept": "text/html"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        page = response.read(1_500_000).decode("utf-8", "ignore")
    posting = extract(url, page)
    if not posting["title"]:
        raise ValueError("could not read a title from the page")
    return posting


def _result_text(result: Any) -> str:
    parts = []
    for part in getattr(result, "content", []) or []:
        if isinstance(part, dict) and part.get("type") == "text":
            parts.append(str(part.get("text") or ""))
    return "\n".join(parts).strip()


def _from_text(url: str, text: str) -> dict[str, Any]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = next((line.lstrip("# ").strip() for line in lines if line.startswith("# ")), "")
    location = next((line for line in lines[1:6]
                     if _looks_like_place(line) and not line.startswith("#")), "")
    snippet = _clean(text, 4000)
    return {"url": url, "title": _clean(title), "company": "",
            "location": _clean(location, 80), "snippet": snippet,
            "description": snippet, "source": "link"}


async def _exa_text(url: str, tool: Any) -> str:
    if tool is None:
        from freeda_app.integrations.exa_tool import ExaFetchTool

        tool = ExaFetchTool()
    result = await tool.execute("career_link", {"url": url})
    if getattr(result, "is_error", False):
        return ""
    return _result_text(result)


async def fetch_posting(url: str, *, fetch_tool: Any = None, http: Any = None) -> dict[str, Any]:
    """Exa fetch for the full description; plain HTTP for og/JSON-LD metadata."""
    import asyncio

    description = await _exa_text(url, fetch_tool)
    try:
        posting = await asyncio.to_thread(http or fetch, url)
    except Exception:  # noqa: BLE001 - metadata is best effort; Exa text is enough
        posting = None
    if posting is None:
        if not description:
            raise RuntimeError("could not fetch the posting")
        posting = _from_text(url, description)
    if description:
        posting["description"] = description
        posting["snippet"] = description[:4000]
    else:
        posting.setdefault("description", posting.get("snippet") or "")
    return posting


async def add(url: str, *, client: Any = None, fetch_tool: Any = None,
              http: Any = None) -> dict[str, Any]:
    """Fetch, dedupe, store and score one pasted link. Returns the stored row."""
    from . import profile as prof
    from . import score, store

    canonical = store.canonical_url(str(url or "").strip())
    if not canonical:
        raise ValueError("a posting needs a URL")
    existing = store.get(store.job_id(canonical))
    if existing is not None:
        return existing

    posting = await fetch_posting(canonical, fetch_tool=fetch_tool, http=http)
    outcome = store.upsert(posting)
    jid = outcome["id"]
    result = await score.score_posting(
        {"url": canonical, "title": posting.get("title") or "",
         "company": posting.get("company") or "", "location": posting.get("location") or "",
         "snippet": posting.get("description") or posting.get("snippet") or ""},
        prof.read_cv(), client=client)
    store.set_score(jid, result.get("score"), result.get("reasons") or [])
    threshold = int(prof.read_prefs().get("threshold") or 0)
    if result.get("valid") and int(result.get("score") or 0) >= threshold:
        store.set_state(jid, "briefed")
    return store.get(jid) or {}