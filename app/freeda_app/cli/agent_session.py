"""Session access and pyclaw event marshalling for the agent CLI.

Extracted from ``agent`` — the session-manager accessor, the reasoning filter
and the event-to-dict helpers.
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
from pathlib import Path

from freeda_app.cli.agent import (
    FreedaTUI,
    SESSION_FILE,
    SessionManager,
    discover_tools,
    make_model,
    select_tools,
)

DEBUG_LOG = Path.home() / ".pyclaw" / "freeda_debug.log"

def get_session(persist: bool = True) -> SessionManager:
    if persist:
        session = SessionManager.open(SESSION_FILE)
        if not SESSION_FILE.exists() or SESSION_FILE.stat().st_size == 0: session.write_header()
        return session
    return SessionManager.in_memory()

class ReasoningFilter:
    OPEN, CLOSE = "<think>", "</think>"
    def __init__(self, hold: bool) -> None:
        self.hold = hold
        self.reasoning_segments = 0
        self.reset()
    def reset(self) -> None:
        self.buf = ""
        self.inside = False
        self.decided = False
    @property
    def holding(self) -> bool: return self.hold and not self.decided
    @property
    def hiding(self) -> bool: return self.holding or self.inside
    @staticmethod
    def _partial(buf: str, tag: str) -> int:
        for n in range(min(len(tag) - 1, len(buf)), 0, -1):
            if tag.startswith(buf[-n:]): return n
        return 0
    def feed(self, text: str) -> str:
        self.buf += text
        out = []
        while True:
            if self.holding:
                i = self.buf.find(self.CLOSE)
                if i == -1: break
                self.buf = self.buf[i + len(self.CLOSE):]
                self.decided = True
                self.reasoning_segments += 1
                continue
            if self.inside:
                i = self.buf.find(self.CLOSE)
                if i == -1:
                    self.buf = self.buf[len(self.buf) - self._partial(self.buf, self.CLOSE):]
                    break
                self.buf = self.buf[i + len(self.CLOSE):]
                self.inside = False
                continue
            i, k = self.buf.find(self.OPEN), self.buf.find(self.CLOSE)
            if k != -1 and (i == -1 or k < i):
                out.append(self.buf[:k])
                self.buf = self.buf[k + len(self.CLOSE):]
                self.reasoning_segments += 1
                continue
            if i != -1:
                out.append(self.buf[:i])
                self.buf = self.buf[i + len(self.OPEN):]
                self.inside = True
                continue
            keep = max(self._partial(self.buf, self.OPEN), self._partial(self.buf, self.CLOSE))
            emit = self.buf[: len(self.buf) - keep]
            if emit: out.append(emit)
            self.buf = self.buf[len(self.buf) - keep:]
            break
        return "".join(out)
    def end_segment(self) -> str:
        rest = "" if self.inside else self.buf
        self.reset()
        return rest

THINK_MODE = os.environ.get("FREEDA_THINK_MODE", "hold").lower()
TEXT_EVENTS = {"message_update", "delta", "text_delta", "text", "content_delta"}
TOOL_START = {"tool_start", "tool_call", "tool_use", "tool_execution_start"}
TOOL_END = {"tool_result", "tool_end", "tool_execution_end"}
ERROR_EVENTS = {"error"}
DONE_EVENTS = {"done", "final", "message_complete", "turn_complete"}
DEBUG = os.environ.get("FREEDA_DEBUG") == "1"


def _first(event, *attrs):
    for a in attrs:
        value = getattr(event, a, None)
        if value:
            return value
    return None

def _event_dict(event) -> dict:
    for attr in ("model_dump", "dict"):
        fn = getattr(event, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    return dict(getattr(event, "__dict__", {"repr": repr(event)}))

def _short(value, limit: int = 160) -> str:
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def main() -> None:
    if not sys.stdout.isatty():
        print("Freeda needs an interactive terminal.")
        return
    print("\033[2mStarting Freeda…\033[0m", flush=True)
    found, modules, skipped = discover_tools()
    tools, left_out = select_tools(found, modules)
    model = make_model()
    persist = os.environ.get("FREEDA_FRESH_SESSION", "0") != "1"
    session = get_session(persist=persist)
    await FreedaTUI(tools, left_out, model, session, persist).run()

if __name__ == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass

