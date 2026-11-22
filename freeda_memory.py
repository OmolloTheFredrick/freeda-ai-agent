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
import re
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
# Query rewriting: natural language -> FTS5 OR-of-prefixes
# ---------------------------------------------------------------------------
# The aimemory server passes the query straight to `memories_fts MATCH`, where
# bare words are AND-ed. A natural-language question such as "who built Freeda
# and what language" therefore matches nothing, even when the fact is stored.
# We rewrite it into `"built"* OR "freeda"* OR "language"*` so recall works.
_STOPWORDS = frozenset(
    """
    a about above after again against all also am an and another any are as at
    be because been before being below between both but by can cannot could did
    do does doing down during each either few for from further had has have
    having he her here hers him his how i if in into is it its itself just me
    more most much must my no nor not of off on once only or other our out over
    own same she should so some such than that the their them then there these
    they this those through to too under until up us very was we were what when
    where whether which while who whom why will with would you your yours
    """.split()
)
_TERM_RE = re.compile(r"[\w']+", re.UNICODE)
_QUOTED_RE = re.compile(r'"([^"]+)"')
_FTS_SYNTAX_RE = re.compile(r"\b(?:AND|OR|NOT|NEAR)\b|\*")
_MAX_TERMS = 8


def _rewrite_query(query: str) -> str:
    """Return an FTS5 query that tolerates natural-language input.

    Explicit FTS5 syntax (AND/OR/NOT/NEAR, `*`) is passed through untouched.
    Quoted phrases are preserved as phrases; every other word is lower-cased,
    stripped of stopwords/short tokens and de-duplicated, then emitted as a
    quoted prefix term joined with OR. If nothing survives the filter the
    original query is returned, so the backend still reports honestly.
    """
    text = query.strip()
    if not text or _FTS_SYNTAX_RE.search(text):
        return text

    terms: List[str] = []

    # Phrases the caller quoted on purpose are kept as exact phrases.
    for phrase in _QUOTED_RE.findall(text):
        cleaned = " ".join(_TERM_RE.findall(phrase))
        if cleaned:
            terms.append(f'"{cleaned}"')

    # Everything outside those phrases becomes a prefix term.
    for word in _TERM_RE.findall(_QUOTED_RE.sub(" ", text)):
        low = word.lower()
        if len(low) < 2 or low in _STOPWORDS:
            continue
        terms.append(f'"{low}"*')

    seen: set = set()
    unique: List[str] = []
    for term in terms:
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(term)

    if not unique:
        return text
    return " OR ".join(unique[:_MAX_TERMS])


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
def _principal_id() -> str:
    try:
        from freeda_core import access

        return access.current().id
    except Exception:  # noqa: BLE001 - memory must never block a turn
        return "owner"


def _log_legacy(name: str, detail: str = "") -> None:
    suffix = f": {detail}" if detail else ""
    print(f"[freeda] legacy tool {name} used{suffix}", flush=True)


class MemorySearchTool(BaseTool):
    name = "memory_search"
    description = (
        "Deprecated alias of recall(tiers=['long']): search the user's "
        "long-term memory store. Prefer recall. Arguments: query (string), "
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
        _log_legacy("memory_search", "-> recall(tiers=['long'])")
        try:
            from freeda_core import mem

            items = mem.search(_principal_id(), query, k=limit)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(
                f"memory_search failed: {type(exc).__name__}: {exc}", is_error=True)
        if not items:
            return ToolResult.text(f"I found nothing on {query!r}.")
        return ToolResult.text("\n".join(
            f"[{item['id']}] {item['kind']}: {item['text']}" for item in items))


class MemoryAddTool(BaseTool):
    name = "memory_add"
    description = (
        "Deprecated alias of remember(kind='fact'): save a fact or decision to "
        "long-term memory. Prefer remember. Arguments: content (string, "
        "required), tags (list of strings, optional), source (string, optional)."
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
        tags = [str(t) for t in (args.get("tags") or [])]
        kind = tags[0].lower() if tags else "fact"
        _log_legacy("memory_add", "-> remember(kind='fact')")
        try:
            from freeda_core import mem

            item = mem.remember(_principal_id(), kind=kind, text=content,
                                source=str(args.get("source") or "freeda"),
                                scope=mem.default_scope(),
                                explicit=True)
        except ValueError as exc:
            return ToolResult.text(str(exc), is_error=True)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(
                f"memory_add failed: {type(exc).__name__}: {exc}", is_error=True)
        return ToolResult.text(f"Remembered [{item['id']}]: {item['text']}")
