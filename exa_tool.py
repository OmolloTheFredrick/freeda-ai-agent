"""Native PyClaw tools for Exa AI (Semantic Web Search, Fetch, and Agent).

Exposes three tools to Freeda:
    exa_search(query, num_results) -> Semantic web search results
    exa_fetch(url)                 -> Fetches a webpage as clean markdown
    exa_agent(objective)           -> Runs Exa's deep research agent

``exa_search`` shells out to the Exa MCP server through the ``mcporter`` CLI
(``mcporter call exa.web_search_exa query=... numResults=...``), which is how
Exa is wired up on this machine. ``exa_fetch`` and ``exa_agent`` still call the
Exa HTTP API directly.

The CLI is resolved to an absolute path because Freeda is often launched from
Finder/launchd, which hands it a minimal ``PATH`` that omits Homebrew. Each call
runs in a worker thread so a blocking subprocess never stalls the event loop.

Requires: requests, mcporter (Exa MCP server configured as ``exa``)
Env:      EXA_API_KEY (fetch/agent only)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

EXA_BASE_URL = "https://api.exa.ai"

# ---------------------------------------------------------------------------
# mcporter (Exa MCP server) discovery + execution
# ---------------------------------------------------------------------------
MCPORTER_NAME = "mcporter"
EXA_SERVER = "exa"
EXA_SEARCH_TOOL = "web_search_exa"

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_BIN_CACHE: Optional[str] = None

_MISSING = (
    "mcporter is not installed, or not in a location Freeda can find. "
    "Install it (npm install -g mcporter) and make sure the Exa MCP server is "
    "configured — check `mcporter list exa` from a terminal."
)


def _candidates() -> List[Path]:
    home = Path.home()
    return [
        Path("/opt/homebrew/bin") / MCPORTER_NAME,
        Path("/usr/local/bin") / MCPORTER_NAME,
        home / ".local" / "bin" / MCPORTER_NAME,
    ]


def mcporter_bin() -> Optional[str]:
    """Absolute path to the mcporter CLI, or None when it is missing.

    ``shutil.which`` covers a normal shell; the explicit candidates cover a
    GUI launch. Only a successful lookup is cached, so installing the CLI while
    Freeda is running is still picked up.
    """
    global _BIN_CACHE
    if _BIN_CACHE and os.access(_BIN_CACHE, os.X_OK):
        return _BIN_CACHE

    found = shutil.which(MCPORTER_NAME)
    if not found:
        for candidate in _candidates():
            if candidate.is_file() and os.access(candidate, os.X_OK):
                found = str(candidate)
                break

    _BIN_CACHE = found or None
    return _BIN_CACHE


def _child_env(binary: str) -> Dict[str, str]:
    """Environment for the child with the CLI's directory (and node) on PATH."""
    env = os.environ.copy()
    current = env.get("PATH", "")
    seen = set(filter(None, current.split(os.pathsep)))
    extras = [
        str(Path(binary).parent),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        str(Path.home() / ".local" / "bin"),
    ]
    for extra in extras:
        if extra and extra not in seen:
            current = extra + os.pathsep + current if current else extra
            seen.add(extra)
    env["PATH"] = current
    return env


def _run(args: List[str], timeout: float, env: Dict[str, str]) -> Tuple[int, str, str]:
    result = subprocess.run(
        args, capture_output=True, text=True, timeout=timeout, check=False,
        env=env, stdin=subprocess.DEVNULL,
    )
    return result.returncode, result.stdout or "", result.stderr or ""


async def _call_mcporter(
    args: List[str], timeout: float,
) -> Tuple[Optional[Tuple[int, str, str]], Optional[ToolResult]]:
    """Run mcporter off the event loop.

    Returns ``((rc, stdout, stderr), None)`` or ``(None, error_result)``.
    """
    binary = mcporter_bin()
    if binary is None:
        return None, ToolResult.text(_MISSING, is_error=True)
    command = [binary, *args]
    try:
        return await asyncio.to_thread(_run, command, timeout, _child_env(binary)), None
    except subprocess.TimeoutExpired:
        return None, ToolResult.text(
            f"mcporter {args[0] if args else 'call'} timed out after {timeout:.0f}s",
            is_error=True,
        )
    except Exception as exc:
        return None, ToolResult.text(
            f"Failed to run mcporter: {type(exc).__name__}: {exc}", is_error=True
        )


def _clean(text: str) -> str:
    return _ANSI_RE.sub("", text).strip()


def _trim(text: str, per_block: int = 1500, total: int = 9000) -> str:
    """Cap a search result without flooding the context window.

    mcporter separates results with a bare ``---`` line. Each block keeps its
    Title/URL header while only the (often huge) body text is shortened, so
    every result stays reachable.
    """
    blocks: List[str] = []
    for block in re.split(r"(?m)^\s*---\s*$", text):
        block = block.strip("\n")
        if not block.strip():
            continue
        if len(block) > per_block:
            block = block[:per_block].rstrip() + "\n...[truncated]"
        blocks.append(block)
    out = "\n\n---\n\n".join(blocks)
    if len(out) > total:
        out = out[:total].rstrip() + "\n\n...[truncated]"
    return out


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

        try:
            num_results = int(args.get("num_results", 5))
        except (TypeError, ValueError):
            num_results = 5
        num_results = max(1, min(20, num_results))

        # Run the Exa MCP tool through mcporter. Each argument is its own argv
        # element, so no shell quoting is needed and the query cannot inject.
        selector = f"{EXA_SERVER}.{EXA_SEARCH_TOOL}"
        outcome, failure = await _call_mcporter(
            ["call", selector, f"query={query}", f"numResults={num_results}"], 60
        )
        if failure is not None:
            return failure

        returncode, stdout, stderr = outcome
        if returncode != 0:
            detail = _clean(stderr or stdout or "Unknown error")
            return ToolResult.text(
                f"Exa search failed (exit {returncode}): {detail[:500]}", is_error=True
            )

        results = _clean(stdout)
        if not results:
            return ToolResult.text(f"No results found for: {query}")

        return ToolResult.text(f"Exa Search Results for: '{query}'\n\n{_trim(results)}")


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
