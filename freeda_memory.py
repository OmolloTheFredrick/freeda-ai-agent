"""Long-lived BaseTool wrapper for aimemory-mcp-server.

Spawns `python -m aimemory_mcp.server` exactly once and keeps the
ClientSession open for the lifetime of the process. Every memory_search /
memory_add call reuses that session, so the per-call cost is a single
call_tool round-trip (milliseconds) instead of a process spawn (~1-2s).

The database lives in ./recall/aimemory.db, created on first use. Override
with AIMEMORY_DB in the environment if you want a different location.
"""
from __future__ import annotations

import asyncio
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult


# ---------------------------------------------------------------------------
# Database location: ./recall/aimemory.db (relative to cwd)
# ---------------------------------------------------------------------------
def _db_path() -> Path:
    override = os.environ.get("AIMEMORY_DB")
    if override:
        return Path(override).expanduser().resolve()
    folder = Path.cwd() / "recall"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "aimemory.db"


# ---------------------------------------------------------------------------
# One background event loop, owned by this module
# ---------------------------------------------------------------------------
class _MCPLoop:
    _instance: Optional["_MCPLoop"] = None
    _guard = threading.Lock()

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="aimemory-loop", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    @classmethod
    def get(cls) -> "_MCPLoop":
        with cls._guard:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance


# ---------------------------------------------------------------------------
# Long-lived MCP session
# ---------------------------------------------------------------------------
class _MemorySession:
    """Owns one stdio_client + ClientSession for the whole process."""

    def __init__(self) -> None:
        self._session: Any = None
        self._cm1: Any = None  # stdio_client context manager
        self._cm2: Any = None  # ClientSession context manager
        self._lock = threading.Lock()

    async def _connect(self) -> Any:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        db = _db_path()
        env = {**os.environ, "AIMEMORY_DB": str(db)}
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "aimemory_mcp.server"],
            env=env,
        )
        self._cm1 = stdio_client(params)
        read, write = await self._cm1.__aenter__()
        self._cm2 = ClientSession(read, write)
        session = await self._cm2.__aenter__()
        await session.initialize()
        self._session = session
        return session

    async def _disconnect(self) -> None:
        try:
            if self._cm2 is not None:
                await self._cm2.__aexit__(None, None, None)
        except Exception:
            pass
        try:
            if self._cm1 is not None:
                await self._cm1.__aexit__(None, None, None)
        except Exception:
            pass
        self._session = self._cm1 = self._cm2 = None

    async def call(self, tool: str, args: Dict[str, Any]) -> Any:
        # Fast path: reuse the live session.
        if self._session is not None:
            try:
                return await self._session.call_tool(tool, args)
            except Exception:
                # Session is wedged. Drop it and reconnect once.
                await self._disconnect()
        # (Re)connect.
        session = await self._connect()
        return await session.call_tool(tool, args)

    async def close(self) -> None:
        await self._disconnect()


_SESSION = _MemorySession()


def _run_blocking(coro_fn) -> Any:
    """Run an async callable on the MCP loop and block for the result."""
    loop = _MCPLoop.get().loop
    future = asyncio.run_coroutine_threadsafe(coro_fn(), loop)
    return future.result(timeout=60)


def _flatten(result: Any) -> str:
    parts: List[str] = []
    for block in getattr(result, "content", []) or []:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
        else:
            parts.append(str(block))
    return "\n".join(parts).strip() or "(no output)"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
class MemorySearchTool(BaseTool):
    name = "memory_search"
    description = (
        "Search the user's long-term memory store. Use this when the user asks "
        "'what did we decide about X', 'do you remember Y', or when a task "
        "needs context from a previous session. Arguments: query (string), "
        "limit (int, default 5)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer", "default": 5},
        },
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        limit = int(args.get("limit", 5))
        try:
            result = _run_blocking(
                lambda: _SESSION.call("search_memories", {"query": query, "limit": limit})
            )
        except Exception as exc:
            return ToolResult.text(
                f"memory_search failed: {type(exc).__name__}: {exc}", is_error=True
            )
        return ToolResult.text(_flatten(result))


class MemoryAddTool(BaseTool):
    name = "memory_add"
    description = (
        "Save a fact or decision to long-term memory. Use this when the user "
        "says 'remember that...', or after a decision worth carrying across "
        "sessions. Arguments: content (string, required), tags (list of "
        "strings, optional), source (string, optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "source": {"type": "string"},
        },
        "required": ["content"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        content = str(args.get("content", "")).strip()
        if not content:
            return ToolResult.text("content is required", is_error=True)
        payload = {
            "content": content,
            "tags": list(args.get("tags") or []),
            "source": str(args.get("source") or "freeda"),
        }
        try:
            result = _run_blocking(lambda: _SESSION.call("save_memory", payload))
        except Exception as exc:
            return ToolResult.text(
                f"memory_add failed: {type(exc).__name__}: {exc}", is_error=True
            )
        return ToolResult.text(_flatten(result))