"""One long-lived stdio MCP session, shared by Freeda's MCP-backed tools.

Both the memory wrapper (``freeda_memory.py``) and the Microsoft 365 transport
(``m365_session.py``) spawn their server once and reuse one ``ClientSession`` for
the whole process, so a call costs a single ``call_tool`` round-trip instead of a
process respawn (~1-2s).

The heavy ``mcp`` import stays inside :meth:`MCPSession._connect`, so importing
this module never requires the SDK.
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Callable, List, Optional


class _Loop:
    """One background asyncio loop for every MCP session in the process."""

    _instance: Optional["_Loop"] = None
    _guard = threading.Lock()

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="mcp-loop", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    @classmethod
    def get(cls) -> "_Loop":
        with cls._guard:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance


def run_blocking(coro_fn: Callable[[], Any], timeout: float = 60) -> Any:
    """Run an async callable on the MCP loop and block for its result."""
    loop = _Loop.get().loop
    future = asyncio.run_coroutine_threadsafe(coro_fn(), loop)
    return future.result(timeout=timeout)


def flatten(result: Any) -> str:
    """The text of a ``call_tool`` result, one part per content block."""
    parts: List[str] = []
    for block in getattr(result, "content", []) or []:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
        else:
            parts.append(str(block))
    return "\n".join(parts).strip() or "(no output)"


class MCPSession:
    """Owns one ``stdio_client`` + ``ClientSession`` for the whole process."""

    def __init__(self, name: str, params: Callable[[], Any]) -> None:
        self.name = name
        self._params = params
        self._session: Any = None
        self._cm1: Any = None  # stdio_client context manager
        self._cm2: Any = None  # ClientSession context manager
        self._lock = threading.Lock()

    async def _connect(self) -> Any:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client

        self._cm1 = stdio_client(self._params())
        read, write = await self._cm1.__aenter__()
        self._cm2 = ClientSession(read, write)
        session = await self._cm2.__aenter__()
        await session.initialize()
        self._session = session
        return session

    async def _disconnect(self) -> None:
        for cm in (self._cm2, self._cm1):
            try:
                if cm is not None:
                    await cm.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001 - a wedged session must still clear
                pass
        self._session = self._cm1 = self._cm2 = None

    async def _live(self) -> Any:
        return self._session if self._session is not None else await self._connect()

    async def call(self, tool: str, args: dict) -> Any:
        """Call one tool, reconnecting once if the live session is wedged."""
        session = await self._live()
        try:
            return await session.call_tool(tool, args)
        except Exception:  # noqa: BLE001 - drop the wedged session and retry once
            await self._disconnect()
            session = await self._connect()
            return await session.call_tool(tool, args)

    async def list_tools(self) -> List[str]:
        session = await self._live()
        try:
            result = await session.list_tools()
        except Exception:  # noqa: BLE001 - as above
            await self._disconnect()
            session = await self._connect()
            result = await session.list_tools()
        return [t.name for t in (getattr(result, "tools", None) or [])]

    async def close(self) -> None:
        await self._disconnect()
