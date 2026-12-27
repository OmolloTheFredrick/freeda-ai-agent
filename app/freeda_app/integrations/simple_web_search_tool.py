"""Simple Search Tool for Freeda.
Wraps the native PyClaw web_search and web_fetch tools into a single, fast interface.
"""
from __future__ import annotations

import asyncio
import html
import re
from typing import Any, Dict, List
from urllib.parse import parse_qs, unquote, urlsplit

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

# web_search renders results as markdown links: "[Title](url)\n   snippet".
_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(\s*([^)\s]+)\s*\)")
_BARE_URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]]+")


def _result_text(res: ToolResult) -> str:
    """ToolResult keeps its payload in `content`, not `.text`."""
    return "\n".join(
        block.get("text", "")
        for block in getattr(res, "content", [])
        if block.get("type") == "text"
    )


def _clean_url(raw: str) -> str:
    """Normalise a search-result URL into something WebFetchTool can fetch.

    DuckDuckGo (the default, keyless provider) returns protocol-relative
    redirect links: ``//duckduckgo.com/l/?uddg=<url-encoded target>&rut=...``.
    Those are not fetchable URLs, so unwrap them to the real target.
    """
    url = html.unescape(raw.strip().strip("<>").rstrip(".,;"))
    if url.startswith("//"):
        url = "https:" + url
    parts = urlsplit(url)
    if parts.netloc.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
        target = parse_qs(parts.query).get("uddg", [""])[0]
        if target:
            url = unquote(target)
    return url


def _extract_urls(text: str, limit: int = 3) -> list[str]:
    """Pull result URLs out of ``web_search`` output.

    The old implementation looked for whitespace-delimited tokens starting with
    ``http``, which never matches a markdown link — so every search reported
    "No URLs found".
    """
    found: list[str] = []
    for candidate in _MD_LINK_RE.findall(text) + _BARE_URL_RE.findall(text):
        url = _clean_url(candidate)
        if url.startswith(("http://", "https://")) and url not in found:
            found.append(url)
        if len(found) >= limit:
            break
    return found


class SimpleWebSearchTool(BaseTool):
    name = "simple_web_search"
    description = (
        "A fast, simple web search. Use this for general knowledge, quick facts, "
        "or when you don't need deep research. It searches the web, picks the top 3 results, "
        "and reads their content. For complex research or difficult-to-scrape sites, "
        "use exa_search or exa_agent instead."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The search query."},
        },
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)

        # We need to lazily import the built-in PyClaw tools so we don't 
        # cause circular imports during discovery.
        try:
            from pyclaw.agents.tools.web_tools import WebSearchTool, WebFetchTool
            search_tool = WebSearchTool()
            fetch_tool = WebFetchTool()
        except ImportError:
            return ToolResult.text(
                "PyClaw native web_search/web_fetch tools are not installed.", 
                is_error=True
            )

        try:
            # 1. Search
            search_res = await search_tool.execute("simple_web_search_call", {"query": query, "num_results": 3})
            if search_res.is_error:
                return ToolResult.text(f"Search failed: {_result_text(search_res)}", is_error=True)

            # The search output is markdown links (see _extract_urls), so pull
            # the real result URLs out of it — unwrapping DuckDuckGo redirects.
            urls = _extract_urls(_result_text(search_res))

            if not urls:
                return ToolResult.text(f"No URLs found in search results for: {query}")

            # 2. Fetch Top 3 concurrently
            fetch_tasks = []
            for url in urls:
                fetch_tasks.append(fetch_tool.execute("simple_web_search_call", {"url": url}))
            
            fetch_results = await asyncio.gather(*fetch_tasks, return_exceptions=True)

            # 3. Assemble the final report
            report = [f"### Simple Search Results for: {query}\n"]
            for url, res in zip(urls, fetch_results):
                if isinstance(res, Exception):
                    report.append(f"**{url}**\n(Failed to fetch: {res})\n")
                elif isinstance(res, ToolResult):
                    if res.is_error:
                        report.append(f"**{url}**\n(Error: {_result_text(res)})\n")
                    else:
                        # Truncate to save tokens
                        text = _result_text(res)[:2500].replace("\n\n", "\n")
                        report.append(f"**{url}**\n{text}...\n")
                        
            return ToolResult.text("\n".join(report))

        except Exception as exc:
            return ToolResult.text(f"Simple search failed: {type(exc).__name__}: {exc}", is_error=True)
