"""Native PyClaw tools for Exa AI (Semantic Web Search, Fetch, and Agent).

Exposes three tools to Freeda, all routed through the ``mcporter`` CLI:
    exa_search(query, num_results) -> semantic web search (web_search_exa)
    exa_fetch(url)                 -> clean page markdown (web_fetch_exa)
    exa_agent(objective)           -> deep research (agent_run)

Search and fetch use the configured ``exa`` MCP server. Deep research is only
exposed by Exa's MCP endpoint once it is authenticated, so ``exa_agent`` calls
the endpoint ad-hoc with ``EXA_API_KEY`` in an ``x-api-key`` header — mcporter
expands ``${EXA_API_KEY}`` itself, so the key never appears on the command line.

The CLI is resolved to an absolute path because Freeda is often launched from
Finder/launchd, which hands it a minimal ``PATH`` that omits Homebrew. Each call
runs in a worker thread so a blocking subprocess never stalls the event loop.

Requires: mcporter, with the Exa MCP server configured as ``exa``
Env:      EXA_API_KEY (exa_agent only)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

# ---------------------------------------------------------------------------
# mcporter (Exa MCP server) discovery + execution
# ---------------------------------------------------------------------------
MCPORTER_NAME = "mcporter"
EXA_SERVER = "exa"
EXA_SEARCH_TOOL = "web_search_exa"
EXA_FETCH_TOOL = "web_fetch_exa"
EXA_AGENT_TOOL = "agent_run"

# Exa exposes ``agent_run`` only on an authenticated endpoint. The ``freeda=1``
# marker keeps this ad-hoc URL distinct from the configured ``exa`` server,
# otherwise mcporter dedupes them by URL and silently uses the unauthenticated
# entry (which has no research tools).
EXA_MCP_URL = "https://mcp.exa.ai/mcp"
EXA_MCP_RESEARCH_URL = f"{EXA_MCP_URL}?freeda=1"
_AGENT_URL_HEADER = "x-api-key=${EXA_API_KEY}"

# Terminal run states. Anything else (queued/running/...) is polled.
_AGENT_DONE = {
    "completed", "complete", "succeeded", "success", "done",
    "failed", "error", "cancelled", "canceled", "stopped",
}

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


def _cap(text: str, limit: int) -> str:
    """Shorten text to ``limit`` characters with a truncation marker."""
    if len(text) > limit:
        return text[:limit].rstrip() + "\n\n...[truncated]"
    return text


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
        blocks.append(_cap(block, per_block))
    return _cap("\n\n---\n\n".join(blocks), total)


# ---------------------------------------------------------------------------
# Exa Agent (deep research) helpers
# ---------------------------------------------------------------------------
def _agent_args(payload: Dict[str, object]) -> List[str]:
    """mcporter argv for an authenticated ``agent_run`` call.

    The endpoint is passed ad-hoc because the configured server does not expose
    research tools; ``--args`` JSON avoids ambiguity with the URL query string.
    """
    return [
        "call",
        "--http-url", EXA_MCP_RESEARCH_URL,
        "--header", _AGENT_URL_HEADER,
        "--tool", EXA_AGENT_TOOL,
        "--output", "json",
        "--timeout", "240000",
        "--args", json.dumps(payload),
    ]


def _agent_payload(stdout: str) -> Optional[dict]:
    """Parse an ``agent_run`` result, or None when the output is not one."""
    try:
        data = json.loads(stdout)
    except (TypeError, ValueError):
        return None
    if isinstance(data, dict) and (
        "status" in data or "output" in data or "runId" in data
    ):
        return data
    return None


def _agent_report(data: dict) -> str:
    """Render a run's text plus its grounding citations."""
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    text = str(output.get("text") or data.get("text") or "").strip()

    citations: List[str] = []
    for group in output.get("grounding") or []:
        if not isinstance(group, dict):
            continue
        for cite in group.get("citations") or []:
            if isinstance(cite, dict) and cite.get("url"):
                title = cite.get("title") or cite["url"]
                citations.append(f"- {title} — {cite['url']}")

    parts = [text] if text else []
    if citations:
        if parts:
            parts.append("")
        parts.append("Sources:")
        parts.extend(dict.fromkeys(citations))
    return "\n".join(parts).strip()


# ---------------------------------------------------------------------------
# Tool 1: Exa Search
# ---------------------------------------------------------------------------
class ExaSearchTool(BaseTool):
    name = "exa_search"
    description = (
        "Search the web semantically using Exa AI. Use for current or time-sensitive "
        "information, including weather, news, prices, schedules, and current events, "
        "as well as research papers, code examples, and niche topics. Call this "
        "whenever the user asks a question whose answer may have changed; do not "
        "wait for them to explicitly request a search. "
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

        # web_fetch_exa takes an array; a single element is passed as one argv
        # token (comma-joining multiple URLs is NOT supported by mcporter).
        outcome, failure = await _call_mcporter(
            ["call", f"{EXA_SERVER}.{EXA_FETCH_TOOL}", f"urls={url}",
             "maxCharacters=8000"], 60
        )
        if failure is not None:
            return failure

        returncode, stdout, stderr = outcome
        if returncode != 0:
            detail = _clean(stderr or stdout or "Unknown error")
            return ToolResult.text(
                f"Exa fetch failed (exit {returncode}): {detail[:500]}", is_error=True
            )

        text = _clean(stdout)
        if not text:
            return ToolResult.text(
                f"Could not fetch content for: {url}", is_error=True
            )

        return ToolResult.text(f"Content from {url}:\n\n{_cap(text, 9000)}")


# ---------------------------------------------------------------------------
# Tool 3: Exa Agent (Deep Research)
# ---------------------------------------------------------------------------
class ExaAgentTool(BaseTool):
    name = "exa_agent"
    description = (
        "Run a deep research task using Exa's autonomous Agent (via mcporter). "
        "Provide a complex objective (e.g., 'Compare the pricing of Pinecone vs Weaviate'). "
        "The agent performs multiple searches, reads pages, and returns a report with sources. "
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

        if not os.environ.get("EXA_API_KEY", "").strip():
            return ToolResult.text(
                "exa_agent needs EXA_API_KEY: Exa only exposes its research tool "
                "on an authenticated MCP endpoint. Add EXA_API_KEY to your .env.",
                is_error=True,
            )

        # Start a run, then resume it with the returned run id until it finishes.
        payload: Dict[str, object] = {"query": objective}
        deadline = time.monotonic() + 180.0
        data: Optional[dict] = None
        latest = ""

        while True:
            outcome, failure = await _call_mcporter(_agent_args(payload), 240)
            if failure is not None:
                return failure

            returncode, stdout, stderr = outcome
            if returncode != 0:
                detail = _clean(stderr or stdout or "Unknown error")
                return ToolResult.text(
                    f"Exa agent failed (exit {returncode}): {detail[:500]}",
                    is_error=True,
                )

            raw = _clean(stdout)
            data = _agent_payload(raw)
            if data is None:
                # Older endpoint or a plain error string: return it verbatim.
                if raw:
                    return ToolResult.text(raw)
                return ToolResult.text("Exa agent returned no output.", is_error=True)

            report = _agent_report(data)
            if report:
                latest = report

            status = str(data.get("status") or "").lower()
            if data.get("success") is False:
                message = data.get("error") or latest or "the run failed"
                return ToolResult.text(f"Exa agent failed: {message}", is_error=True)
            if status in _AGENT_DONE or data.get("outputReady"):
                if status in {"failed", "error", "cancelled", "canceled", "stopped"}:
                    return ToolResult.text(
                        f"Exa agent stopped ({status}): {latest or 'no output'}",
                        is_error=True,
                    )
                if latest:
                    return ToolResult.text(f"Exa Research Report: {objective}\n\n{latest}")
                return ToolResult.text(
                    "Exa agent completed but returned no output.", is_error=True
                )

            run_id = str(data.get("id") or data.get("runId") or "")
            if not run_id or time.monotonic() >= deadline:
                note = "Exa agent is still running"
                if run_id:
                    note += f" (run {run_id}); ask me to continue when it finishes"
                return ToolResult.text(
                    f"{latest}\n\n{note}" if latest else note
                )

            payload = {"runId": run_id}
            await asyncio.sleep(3.0)
