"""Memory tools for Freeda: identity, contacts, working memory.

This module owns the curated markdown files:
  * freeda_identity.md   - name, preferences, active project (read + append)
  * freeda_contacts.md   - people directory
  * freeda_working.md    - session-scoped working memory

Long-term recall (the aimemory recall graph) lives in freeda_memory.py.
The tools here are deliberately named working_memory_* to avoid collision
with freeda_memory's memory_add/memory_search.
"""
from __future__ import annotations

import difflib
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

HOME = Path.home() / ".pyclaw"
IDENTITY = HOME / "freeda_identity.md"
CONTACTS = HOME / "freeda_contacts.md"
WORKING = HOME / "freeda_working.md"
LOCK_FILE = HOME / ".memory.lock"

WORKING_HEADER = "# Working Memory"
WORKING_MAX_LINES = 200
WORKING_MAX_CHARS = 16_000
SESSION_MARKER_PREFIX = "<!-- session: "

_SESSION_ID: ContextVar[str] = ContextVar("freeda_memory_session", default="")
_THREAD_LOCK = threading.RLock()

_NESTED_BULLET = re.compile(r"^\s+-\s+(.+)$")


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


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _as_text(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    return str(value or "").strip()


def _contact_email(fields: Dict[str, Any]) -> str:
    for key in ("primary email", "email", "work email", "other emails"):
        value = fields.get(key)
        if isinstance(value, list):
            for item in value:
                if str(item).strip():
                    return str(item).strip()
        elif str(value or "").strip():
            return str(value).strip()
    return ""


def _add_nested(fields: Dict[str, Any], key: str, value: str) -> None:
    current = fields.get(key)
    if isinstance(current, list):
        current.append(value)
    elif current:
        fields[key] = [current, value]
    else:
        fields[key] = [value]


def _add_continuation(fields: Dict[str, Any], key: str, value: str) -> None:
    current = fields.get(key)
    if isinstance(current, list):
        if current:
            current[-1] = f"{current[-1]} {value}".strip()
        else:
            current.append(value)
    elif current:
        fields[key] = f"{current} {value}".strip()
    else:
        fields[key] = value


def _parse_field(line: str) -> Optional[tuple[str, str]]:
    stripped = line.strip()
    if not stripped.startswith("- "):
        return None
    content = stripped[2:].strip()
    if not content:
        return None
    if content.startswith("**"):
        end = content.find("**", 2)
        if end == -1:
            return None
        key = content[2:end].strip().rstrip(":")
        rest = content[end + 2:].strip()
        if not rest.startswith(":"):
            return None
        return key, rest[1:].strip()
    if ":" not in content:
        return None
    key, value = content.split(":", 1)
    key = key.strip()
    if not key or key.lower().startswith(("http", "https")):
        return None
    return key, value.strip()


def _parse_contacts(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    last_key: Optional[str] = None

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("## "):
            if current:
                out.append(current)
            current = {"name": line[3:].strip(), "fields": {}}
            last_key = None
            continue
        if current is None:
            continue
        if not line.strip():
            last_key = None
            continue

        parsed = _parse_field(line)
        if parsed:
            key, value = parsed
            key = key.lower()
            if key in current["fields"] and value:
                _add_nested(current["fields"], key, value)
            else:
                current["fields"][key] = value
            last_key = key
            continue

        if line[:1].isspace():
            nested = _NESTED_BULLET.match(line)
            if nested and last_key:
                _add_nested(current["fields"], last_key, nested.group(1).strip())
                continue
            if last_key:
                _add_continuation(current["fields"], last_key, line.strip())
                continue
        last_key = None

    if current:
        out.append(current)
    return out


def _match_contacts(records: List[Dict[str, Any]], name: str) -> List[Dict[str, Any]]:
    query = name.strip().lower()
    if not query:
        return []

    exact = [record for record in records if record["name"].strip().lower() == query]
    if exact:
        return exact

    contains = [record for record in records if query in record["name"].lower()]
    if contains:
        return contains

    reverse = [record for record in records if record["name"].lower() in query]
    if reverse:
        return reverse

    by_lower = {record["name"].lower(): record for record in records}
    close = difflib.get_close_matches(query, list(by_lower), n=5, cutoff=0.5)
    return [by_lower[item] for item in close]


def _format_fields(fields: Dict[str, Any]) -> str:
    lines: List[str] = []
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"- {key}:")
            lines.extend(f"  - {item}" for item in value)
        else:
            lines.append(f"- {key}: {value}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------
IDENTITY_MAX_LINE = 1000
IDENTITY_DEFAULT_SECTION = "Preferences"


def _section_bounds(lines: List[str], heading: str) -> Optional[int]:
    """Index of the `# heading` line, or None when the section is missing."""
    target = heading.strip().lower()
    for index, line in enumerate(lines):
        if line.strip().lower() == target:
            return index
    return None


def _append_to_section(text: str, section: str, line: str) -> str:
    """Append one ``- line`` bullet to ``# section``, creating it if needed.

    The bullet goes after the section's last content line and before the next
    ``# `` heading, so the file keeps its section order and a blank separator.
    """
    lines = text.rstrip().splitlines() if text.strip() else []
    heading = f"# {section}".strip()
    entry = f"- {line}"

    start = _section_bounds(lines, heading)
    if start is None:
        block = [heading, "", entry]
        if lines:
            return "\n".join(lines + [""] + block) + "\n"
        return "\n".join(block) + "\n"

    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("# "):
            end = index
            break
    # Insert after the last non-blank line, leaving a blank line before the
    # next heading (or at the end of the file).
    while end - 1 > start and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, entry)
    return "\n".join(lines) + "\n"


class IdentityGetTool(BaseTool):
    name = "identity_get"
    description = (
        "Return the user's identity file: name, preferences, work history, "
        "active project. Call this at the start of a chat or plan turn if "
        "the user's preferences or context matter."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        text = _read(IDENTITY)
        if not text:
            return ToolResult.text("identity file is empty", is_error=True)
        return ToolResult.text(text)


class IdentityAddTool(BaseTool):
    name = "identity_add"
    description = (
        "Append a lasting fact or preference to the user's identity file. Use "
        "this when the user states a durable preference, a personal fact, or "
        "asks you to remember something about them across sessions. Not for "
        "session notes (use working_memory_add) or general recall (use "
        "memory_add). Arguments: line (string, one sentence), section "
        "(string, optional; e.g. Preferences, Work, Interests; defaults to "
        "Preferences)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "line": {"type": "string"},
            "section": {"type": "string", "default": IDENTITY_DEFAULT_SECTION},
        },
        "required": ["line"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        line = re.sub(r"\s+", " ", str(args.get("line", ""))).strip()
        if line.startswith("- "):
            line = line[2:].strip()
        if not line:
            return ToolResult.text("line is required", is_error=True)
        if len(line) > IDENTITY_MAX_LINE:
            line = line[:IDENTITY_MAX_LINE].rstrip()

        section = re.sub(
            r"\s+", " ", str(args.get("section") or IDENTITY_DEFAULT_SECTION)
        ).strip().lstrip("#").strip() or IDENTITY_DEFAULT_SECTION

        try:
            with _file_lock():
                current = _read_unlocked(IDENTITY)
                existing = {
                    _normalise(item[2:])
                    for item in current.splitlines()
                    if item.startswith("- ")
                }
                if _normalise(line) in existing:
                    return ToolResult.text(f"already recorded: {line}")
                _write_unlocked(IDENTITY, _append_to_section(current, section, line))
        except OSError as exc:
            return ToolResult.text(f"could not write identity: {exc}", is_error=True)
        return ToolResult.text(f"added to {section}: {line}")


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------
class ContactsSearchTool(BaseTool):
    name = "contacts_search"
    description = (
        "Search contacts by name, email, role, or notes. Call before emailing "
        "someone or when the user mentions a person."
    )
    parameters = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip().lower()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        hits = [
            record for record in _parse_contacts(_read(CONTACTS))
            if query in (
                record["name"] + " "
                + " ".join(_as_text(value) for value in record["fields"].values())
            ).lower()
        ]
        if not hits:
            return ToolResult.text(f"no contact matches {query!r}")
        return ToolResult.text("\n".join(
            f"- {record['name']} <{_contact_email(record['fields']) or 'no email'}>"
            for record in hits
        ))


class ContactsGetTool(BaseTool):
    name = "contacts_get"
    description = "Return one full contact record by name, with fuzzy matching."
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        name = str(args.get("name", "")).strip()
        if not name:
            return ToolResult.text("name is required", is_error=True)
        matches = _match_contacts(_parse_contacts(_read(CONTACTS)), name)
        if not matches:
            return ToolResult.text(f"contact {name!r} not found", is_error=True)
        if len(matches) > 1:
            options = "\n".join(f"- {record['name']}" for record in matches)
            return ToolResult.text(
                f"Multiple contacts match {name!r}:\n{options}\n"
                "Call contacts_get with the full name."
            )
        record = matches[0]
        return ToolResult.text(
            f"## {record['name']}\n{_format_fields(record['fields'])}"
        )


# ---------------------------------------------------------------------------
# Working memory (renamed from memory_* to avoid collision with
# freeda_memory's memory_add / memory_search)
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
            return ToolResult.text(f"could not clear: {exc}", is_error=True)
        return ToolResult.text(f"working memory cleared for session {_session_id()}")