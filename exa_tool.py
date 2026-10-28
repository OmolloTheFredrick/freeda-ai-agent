"""Native PyClaw tools for Exa AI (Semantic Web Search, Fetch, and Agent).

Exposes three tools to Freeda:
    exa_search(query, num_results) -> Semantic web search results
    exa_fetch(url)                 -> Fetches a webpage as clean markdown
    exa_agent(objective)           -> Runs Exa's deep research agent

Requires: requests
Env:      EXA_API_KEY
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict

import requests

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

EXA_BASE_URL = "https://api.exa.ai"

def _auth_headers() -> Dict[str, str]:
    api_key = os.environ.get("EXA_API_KEY", "").strip()
    if not api_key:
        raise PermissionError("EXA_API_KEY is not set in the environment or .env file.")
    return {
        "x-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

# ---------------------------------------------------------------------------
# Tool 1: Exa Search
# ---------------------------------------------------------------------------
class ExaSearchTool(BaseTool):
    name = "exa_search"
    description = (
        "Search the web semantically using Exa AI. Better than standard keyword search "
        "for finding research papers, code examples, and niche topics. "
        "Arguments: query (string, required), num_results (int, default 5)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The search query."},
            "num_results": {"type": "integer", "default": 5, "description": "Number of results to return."},
        },
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        
        num_results = int(args.get("num_results", 5))
        
        payload = {
            "query": query,
            "numResults": num_results,
            "contents": {"text": {"maxCharacters": 1000}}  # get a snippet
        }
        
        try:
            r = requests.post(f"{EXA_BASE_URL}/search", headers=_auth_headers(), json=payload, timeout=15)
            if r.status_code == 401:
                return ToolResult.text("Exa API: 401 Unauthorized — check EXA_API_KEY.", is_error=True)
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            return ToolResult.text(f"Exa search failed: {type(exc).__name__}: {exc}", is_error=True)

        results = data.get("results", [])
        if not results:
            return ToolResult.text(f"No results found for: {query}")

        lines = [f"Exa Search Results for: '{query}'\n"]
        for i, res in enumerate(results, 1):
            title = res.get("title") or "Untitled"
            url = res.get("url") or ""
            snippet = res.get("text", "").replace("\n", " ").strip()
            lines.append(f"{i}. {title}\n   URL: {url}\n   Snippet: {snippet[:300]}...\n")
            
        return ToolResult.text("\n".join(lines))


# ---------------------------------------------------------------------------
# Tool 2: Exa Fetch
# ---------------------------------------------------------------------------
class ExaFetchTool(BaseTool):
    name = "exa_fetch"
    description = (
        "Fetch the full text content of a URL as clean Markdown. "
        "Uses Exa's built-in crawler, which bypasses many bot-protections and JS-rendering issues. "
        "Arguments: url (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The URL to fetch."},
        },
        "required": ["url"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        url = str(args.get("url", "")).strip()
        if not url:
            return ToolResult.text("url is required", is_error=True)

        payload = {
            "ids": [url],
            "contents": {"text": {"maxCharacters": 8000}}  # Cap at 8k chars to save context
        }

        try:
            r = requests.post(f"{EXA_BASE_URL}/contents", headers=_auth_headers(), json=payload, timeout=20)
            if r.status_code == 401:
                return ToolResult.text("Exa API: 401 Unauthorized — check EXA_API_KEY.", is_error=True)
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            return ToolResult.text(f"Exa fetch failed: {type(exc).__name__}: {exc}", is_error=True)

        results = data.get("results", [])
        if not results:
            return ToolResult.text(f"Could not fetch content for: {url}", is_error=True)

        text = results[0].get("text", "")
        if not text:
            return ToolResult.text(f"Fetched {url} but no text content was returned.", is_error=True)

        return ToolResult.text(f"Content from {url}:\n\n{text}")


# ---------------------------------------------------------------------------
# Tool 3: Exa Agent (Deep Research)
# ---------------------------------------------------------------------------
class ExaAgentTool(BaseTool):
    name = "exa_agent"
    description = (
        "Run a deep research task using Exa's autonomous Agent. "
        "Provide a complex objective (e.g., 'Compare the pricing of Pinecone vs Weaviate'). "
        "The agent will perform multiple searches, read pages, and return a structured report. "
        "Arguments: objective (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "objective": {"type": "string", "description": "The research objective or question."},
        },
        "required": ["objective"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        objective = str(args.get("objective", "")).strip()
        if not objective:
            return ToolResult.text("objective is required", is_error=True)

        payload = {
            "objective": objective,
            "outputSchema": {"type": "text"}  # simple text output
        }

        try:
            # The agent endpoint can take longer, so we use a higher timeout
            r = requests.post(f"{EXA_BASE_URL}/research/v1", headers=_auth_headers(), json=payload, timeout=120)
            if r.status_code == 401:
                return ToolResult.text("Exa API: 401 Unauthorized — check EXA_API_KEY.", is_error=True)
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            return ToolResult.text(f"Exa agent failed: {type(exc).__name__}: {exc}", is_error=True)

        # The response structure might be nested depending on the schema requested
        report = data.get("result", "")
        if not report:
            return ToolResult.text("Exa agent completed but returned no output.", is_error=True)

        return ToolResult.text(f"Exa Research Report: {objective}\n\n{report}")
