"""The principal must survive the real agent thread hand-off.

The agent runs on ``_LoopThread``'s event loop via ``run_coroutine_threadsafe``,
so ``access.use`` must be entered *inside* the coroutine. Blocking tools handed
to ``run_in_executor`` need ``access.bind`` or the ContextVar is lost.
"""
from __future__ import annotations

import asyncio

from freeda_core import access

from freeda_app.runtime import local_qwen_client as lqc

P = access.Principal(id="owner", name="Owner", kind="human", role="owner",
                     surface="desktop", auth="local")


def _run_on_agent_loop(coro):
    thread = lqc._LoopThread.get()
    future = asyncio.run_coroutine_threadsafe(coro, thread.loop)
    return future.result(timeout=10)


def test_principal_visible_through_loop_thread_and_bind():
    async def coro():
        with access.use(P):
            await asyncio.sleep(0)  # cross a suspension point
            loop = asyncio.get_running_loop()
            direct = access.current().id
            bound = await loop.run_in_executor(None, access.bind(access.current))
            return direct, bound.id

    assert _run_on_agent_loop(coro()) == ("owner", "owner")


def test_principal_is_lost_without_bind():
    async def coro():
        with access.use(P):
            loop = asyncio.get_running_loop()
            try:
                await loop.run_in_executor(None, access.current)
            except access.NoPrincipal:
                return "lost"
            return "leaked"

    assert _run_on_agent_loop(coro()) == "lost"


def test_use_resets_after_the_turn():
    async def coro():
        with access.use(P):
            pass
        try:
            access.current()
        except access.NoPrincipal:
            return "reset"
        return "still-set"

    assert _run_on_agent_loop(coro()) == "reset"
