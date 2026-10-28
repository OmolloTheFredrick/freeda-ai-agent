"""Simple Search Tool for Freeda.
Wraps the native PyClaw web_search and web_fetch tools into a single, fast interface.
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult


def _result_text(res: ToolResult) -> str:
    """ToolResult keeps its payload in `content`, not `.text`."""
    return "\n".join(
        block.get("text", "")
        for block in getattr(res, "content", [])
        if block.get("type") == "text"
    )


class SimpleSearchTool(BaseTool):
    name = "simple_search"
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
            search_res = await search_tool.execute("simple_search_call", {"query": query, "num_results": 3})
            if search_res.is_error:
                return ToolResult.text(f"Search failed: {_result_text(search_res)}", is_error=True)

            # The search output is usually a formatted string like:
            # 1. Title - URL
            # 2. Title - URL
            # We need to extract the URLs. 
            lines = _result_text(search_res).splitlines()
            urls = []
            for line in lines:
                if "http" in line:
                    # Try to extract the URL (rudimentary parser)
                    for word in line.split():
                        if word.startswith("http"):
                            urls.append(word.strip("(),[]"))
                            break
                if len(urls) >= 3:
                    break

            if not urls:
                return ToolResult.text(f"No URLs found in search results for: {query}")

            # 2. Fetch Top 3 concurrently
            fetch_tasks = []
            for url in urls:
                fetch_tasks.append(fetch_tool.execute("simple_search_call", {"url": url}))
            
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
