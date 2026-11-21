"""Session-scoped working memory for Freeda.

Working memory is the notepad for the task at hand; it is deliberately named
``working_memory_*`` to avoid colliding with the long-term ``memory_*`` tools.

Phase 2 moved the curated markdown files (master, contacts, relationships,
Freeda's self) into :mod:`freeda_core.memory_files`, which is the only module
that parses or writes them. The contact helpers are re-exported here so older
importers keep working, but new code should import from ``memory_files``.
"""
from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import memory_files

# Compatibility re-exports: the contact parser now lives in memory_files.
from freeda_core.memory_files import (  # noqa: F401
    parse_contacts as _parse_contacts,
    match_contacts as _match_contacts,
    format_fields as _format_fields,
    _as_text,
    _contact_email,
    _normalise,
)

HOME = Path.home() / ".pyclaw"
IDENTITY = memory_files.legacy_identity_path()
CONTACTS = memory_files.legacy_contacts_path()
WORKING = HOME / "freeda_working.md"
LOCK_FILE = HOME / ".memory.lock"

WORKING_HEADER = "# Working Memory"
WORKING_MAX_LINES = 200
WORKING_MAX_CHARS = 16_000
SESSION_MARKER_PREFIX = "<!-- session: "

_SESSION_ID: ContextVar[str] = ContextVar("freeda_memory_session", default="")
_THREAD_LOCK = threading.RLock()


def _session_id() -> str:
    return _SESSION_ID.get().strip() or "default"


def set_session(session_id: Optional[str]) -> None:
    """Set the working-memory session without touching the file."""
    cleaned = re.sub(r"\s+", "-", str(session_id or "").strip()) or "default"
    _SESSION_ID.set(cleaned)


def begin_session(session_id: Optional[str]) -> None:
    """Select a session and reset working memory when the session changes."""
    set_session(session_id)
    with _file_lock():
        _ensure_working_unlocked()


@contextmanager
def _file_lock(exclusive: bool = True) -> Iterator[None]:
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK:
        with LOCK_FILE.open("a+") as handle:
            if fcntl is not None:
                fcntl.flock(
                    handle.fileno(),
                    fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH,
                )
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_unlocked(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _read(path: Path) -> str:
    with _file_lock(exclusive=False):
        return _read_unlocked(path)


def _write_unlocked(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def _marker(session_id: Optional[str] = None) -> str:
    return f"{SESSION_MARKER_PREFIX}{session_id or _session_id()} -->"


def _new_working() -> str:
    return f"{WORKING_HEADER}\n{_marker()}\n"


def _ensure_working_unlocked() -> None:
    text = _read_unlocked(WORKING)
    if _marker() not in text.splitlines():
        _write_unlocked(WORKING, _new_working())


def _trim_working(text: str) -> str:
    lines = text.splitlines()
    body = [
        line for line in lines
        if line.strip() != WORKING_HEADER
        and not line.startswith(SESSION_MARKER_PREFIX)
        and not line.startswith("# Working memory")
    ]
    while body and not body[0].strip():
        body.pop(0)
    if len(body) > WORKING_MAX_LINES:
        body = body[-WORKING_MAX_LINES:]

    output = "\n".join([WORKING_HEADER, _marker()] + body).rstrip()
    while body and len(output) > WORKING_MAX_CHARS:
        body.pop(0)
        output = "\n".join([WORKING_HEADER, _marker()] + body).rstrip()
    return output + "\n"


# ---------------------------------------------------------------------------
# Working memory tools
# ---------------------------------------------------------------------------
class WorkingMemoryAddTool(BaseTool):
    name = "working_memory_add"
    description = (
        "Append one line to the working memory file. Use this to record a "
        "fact, a decision, or the next step you want to remember for the "
        "rest of the session. One sentence."
    )
    parameters = {
        "type": "object",
        "properties": {"line": {"type": "string"}},
        "required": ["line"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        line = re.sub(r"\s+", " ", str(args.get("line", ""))).strip()
        if not line:
            return ToolResult.text("line is required", is_error=True)
        if len(line) > 1000:
            line = line[:1000].rstrip()

        with _file_lock():
            _ensure_working_unlocked()
            current = _read_unlocked(WORKING)
            existing = {
                _normalise(item[2:])
                for item in current.splitlines()
                if item.startswith("- ")
            }
            if _normalise(line) in existing:
                return ToolResult.text(f"already recorded: {line}")
            updated = current.rstrip() + f"\n- {line}\n"
            _write_unlocked(WORKING, _trim_working(updated))
        return ToolResult.text(f"appended: {line}")


class WorkingMemoryGetTool(BaseTool):
    name = "working_memory_get"
    description = (
        "Return the current working memory: the facts, decisions and next "
        "steps recorded during this session. Call this when you're resuming "
        "a task or need to remember what was already decided."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        with _file_lock(exclusive=False):
            text = _read_unlocked(WORKING)
        body = [
            line for line in text.splitlines()
            if line.strip()
            and line.strip() != WORKING_HEADER
            and not line.startswith(SESSION_MARKER_PREFIX)
        ]
        if not body:
            return ToolResult.text("working memory is empty")
        return ToolResult.text("\n".join(body))


class WorkingMemoryClearTool(BaseTool):
    name = "working_memory_clear"
    description = "Clear the working memory file. Use at the end of a task."
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        try:
            with _file_lock():
                _write_unlocked(WORKING, _new_working())
        except OSError as exc:
            return ToolResult.text(f"could not clear working memory: {exc}", is_error=True)
        return ToolResult.text("working memory cleared")
