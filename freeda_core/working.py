"""Per-session working memory (M0 of the memory-tiers plan).

Working memory is the notebook for the task at hand, one file per **logical
session** under the principal's root::

    ~/.freeda/principals/<pid>/working/<session-id>.md

The file is markdown with a fixed set of sections and one structured entry per
line, the same convention as the curated memory files::

    # Working memory: <session title>
    <!-- session: b672cce290a0  updated: 2026-11-21T09:14 -->

    ## Goal
    - [w_01a] Add automatic compaction to Freeda <!-- pinned: no  source: turn:b672cce290a0.seg1#12 -->

    ## Decisions
    - [w_02b] Trigger at 70 percent, target 30 percent <!-- pinned: yes  source: owner -->

Sections are fixed (Goal, Decisions, Constraints, Open items, Findings, Refs).
Decisions and Constraints pin by default; pinned entries are never trimmed when
the file exceeds its budget. This module is the only parser/writer of the file;
the tools in ``working_tools.py`` are thin adapters over it.

Keyed by session id, so switching away and back restores the notebook, and
switching to another session never inherits it (tiers doc §3.2, W3).

Standard library only.
"""
from __future__ import annotations

import os
import random
import re
import threading
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from . import paths

# --------------------------------------------------------------------------- vocabulary

SECTIONS = ("Goal", "Decisions", "Constraints", "Open items", "Findings", "Refs")
PINNED_BY_DEFAULT = ("Decisions", "Constraints")

#: Default budget for one working file (tiers doc §3.2: ~6% of a 32k window).
DEFAULT_MAX_CHARS = 8000
#: Cap on the working block injected into one turn (spec §4.1 step 5).
DEFAULT_BLOCK_CHARS = 2400

LEGACY_HEADER = "# Working Memory"
LEGACY_MARKER_PREFIX = "<!-- session: "

_ENTRY_RE = re.compile(
    r"^\s*-\s*\[(?P<id>w_[0-9a-fA-F]+)\]\s*(?P<text>.*?)"
    r"(?:\s*<!--\s*(?P<attrs>.*?)\s*-->)?\s*$"
)
_HEADING_RE = re.compile(r"^\s*##\s+(?P<name>.+?)\s*$")
_META_RE = re.compile(r"^\s*<!--\s*session:\s*(?P<session>.*?)\s+updated:\s*(?P<updated>.*?)\s*-->\s*$")
_TITLE_RE = re.compile(r"^#\s+Working memory:\s*(?P<title>.*?)\s*$")

_SESSION: ContextVar[str] = ContextVar("freeda_working_session", default="")
_LOCK = threading.RLock()

#: The last working block injected per ``(principal, session)`` and the segment
#: it went into, so an unchanged notebook is not re-injected every turn (spec
#: §3.2 rule 5). Process-local on purpose: a restart re-injects once, which is
#: harmless, and never duplicates inside one long-lived conversation.
_INJECTED: dict[tuple[str, str], tuple[str, str]] = {}


# --------------------------------------------------------------------------- session scope

def set_session(session_id: Optional[str]) -> str:
    """Remember the current logical session id (sanitised) for later calls."""
    cleaned = _safe_key(session_id) or "default"
    _SESSION.set(cleaned)
    return cleaned


def session() -> str:
    """The current logical session id, or ``""`` when none is set."""
    return _SESSION.get().strip()


def begin_session(session_id: Optional[str]) -> str:
    """Select a session and import the legacy notebook once, if present."""
    key = set_session(session_id)
    try:
        import_legacy("owner", key)
    except Exception:  # noqa: BLE001 - the import is best effort
        pass
    return key


def _safe_key(session_id: Optional[str]) -> str:
    raw = str(session_id or "").strip()
    return re.sub(r"[^A-Za-z0-9._-]", "_", raw)


# --------------------------------------------------------------------------- paths

def working_dir(principal: str = "owner") -> Path:
    return paths.principal_root(str(principal or "owner")) / "working"


def path(principal: str, session_id: str) -> Path:
    """The working file for one ``(principal, session)`` pair."""
    return working_dir(principal) / f"{_safe_key(session_id) or 'default'}.md"


def legacy_path() -> Path:
    """The pre-M0 global notebook; overridable so tests never read the real one."""
    override = os.environ.get("FREEDA_LEGACY_WORKING")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".pyclaw" / "freeda_working.md"


# --------------------------------------------------------------------------- entry model

def new_id(existing: Iterable[str] = ()) -> str:
    """A unique ``w_xxx`` entry id, not already in ``existing``."""
    taken = {str(x) for x in existing}
    for _ in range(1000):
        candidate = "w_" + "".join(random.choice("0123456789abcdef") for _ in range(3))
        if candidate not in taken:
            return candidate
    # Astronomically unlikely; fall back to a wider space.
    return "w_" + "".join(random.choice("0123456789abcdef") for _ in range(8))


def _default_pinned(section: str, pin: Optional[bool]) -> bool:
    if pin is not None:
        return bool(pin)
    return str(section) in PINNED_BY_DEFAULT


def _parse_attrs(raw: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for part in re.split(r"\s{2,}", str(raw or "").strip()):
        if ":" in part:
            key, value = part.split(":", 1)
            key = key.strip().lower()
            if key:
                attrs[key] = value.strip()
    return attrs


def _render_attrs(entry: dict[str, Any]) -> str:
    attrs = [f"pinned: {'yes' if entry.get('pinned') else 'no'}"]
    if entry.get("source"):
        attrs.append(f"source: {entry['source']}")
    if entry.get("status"):
        attrs.append(f"status: {entry['status']}")
    if entry.get("kind"):
        attrs.append(f"kind: {entry['kind']}")
    return "  ".join(attrs)


class WorkingFile:
    """One parsed working file: title, session marker and ordered entries."""

    def __init__(self, *, title: str = "", session_id: str = "",
                 updated: str = "", entries: Optional[list[dict[str, Any]]] = None):
        self.title = title
        self.session_id = session_id
        self.updated = updated
        self.entries: list[dict[str, Any]] = list(entries or [])

    # -- queries
    def in_section(self, section: Optional[str] = None) -> list[dict[str, Any]]:
        if not section:
            return list(self.entries)
        wanted = str(section).strip().lower()
        return [e for e in self.entries if e["section"].lower() == wanted]

    def find(self, entry_id: str) -> Optional[dict[str, Any]]:
        for entry in self.entries:
            if entry["id"] == entry_id:
                return entry
        return None

    def ids(self) -> list[str]:
        return [e["id"] for e in self.entries]

    def is_empty(self) -> bool:
        return not self.entries

    # -- mutation
    def add(self, section: str, text: str, *, pin: Optional[bool] = None,
            source: str = "", status: str = "", kind: str = "") -> dict[str, Any]:
        section = _canonical_section(section)
        entry = {
            "id": new_id(self.ids()),
            "section": section,
            "text": _one_line(text),
            "pinned": _default_pinned(section, pin),
            "source": str(source or "").strip(),
            "status": str(status or "").strip(),
            "kind": str(kind or "").strip(),
        }
        self.entries.append(entry)
        return entry

    def update(self, entry_id: str, *, text: Optional[str] = None,
               status: Optional[str] = None, pin: Optional[bool] = None,
               source: Optional[str] = None) -> Optional[dict[str, Any]]:
        entry = self.find(entry_id)
        if entry is None:
            return None
        if text is not None:
            entry["text"] = _one_line(text)
        if status is not None:
            entry["status"] = str(status).strip()
        if pin is not None:
            entry["pinned"] = bool(pin)
        if source is not None:
            entry["source"] = str(source).strip()
        return entry

    def remove(self, entry_id: str) -> bool:
        before = len(self.entries)
        self.entries = [e for e in self.entries if e["id"] != entry_id]
        return len(self.entries) != before

    # -- rendering
    def render(self, *, stamp: bool = True) -> str:
        title = self.title or "session"
        updated = self.updated or _now()
        lines = [f"# Working memory: {title}"]
        lines.append(f"<!-- session: {self.session_id or 'default'}  updated: {updated} -->")
        for section in SECTIONS:
            lines.append("")
            lines.append(f"## {section}")
            for entry in self.entries:
                if entry["section"] == section:
                    lines.append(f"- [{entry['id']}] {entry['text']} "
                                 f"<!-- {_render_attrs(entry)} -->")
        if stamp:
            self.updated = updated
        return "\n".join(lines).rstrip() + "\n"

    def status(self, *, max_items: int = 4) -> str:
        """A short "where are we" status: open items first, then goal/decisions."""
        parts: list[str] = []
        open_items = [e for e in self.entries
                      if e["section"] == "Open items"
                      and str(e.get("status") or "open").lower() != "done"]
        goal = self.in_section("Goal")
        decisions = self.in_section("Decisions")
        if open_items:
            parts.append("Open items: " + "; ".join(
                e["text"] for e in open_items[:max_items]))
        if goal:
            parts.append("Goal: " + goal[0]["text"])
        if decisions:
            parts.append("Decisions: " + "; ".join(
                e["text"] for e in decisions[-max_items:]))
        if not parts:
            return "Working memory is empty."
        return "\n".join(parts)


# --------------------------------------------------------------------------- parse / write

def _one_line(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _canonical_section(section: Any) -> str:
    raw = _one_line(section).lower()
    for known in SECTIONS:
        if raw == known.lower():
            return known
    # Common aliases.
    aliases = {
        "goals": "Goal", "decision": "Decisions", "constraint": "Constraints",
        "open": "Open items", "todo": "Open items", "todos": "Open items",
        "finding": "Findings", "note": "Findings", "notes": "Findings",
        "ref": "Refs", "references": "Refs", "files": "Refs",
    }
    return aliases.get(raw, "Findings")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M")


def parse(text: str) -> WorkingFile:
    """Parse a working file's text into a :class:`WorkingFile`."""
    wf = WorkingFile()
    section = ""
    for line in str(text or "").splitlines():
        title = _TITLE_RE.match(line)
        if title:
            wf.title = title.group("title")
            continue
        meta = _META_RE.match(line)
        if meta:
            wf.session_id = meta.group("session")
            wf.updated = meta.group("updated")
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            section = _canonical_section(heading.group("name"))
            continue
        entry = _ENTRY_RE.match(line)
        if entry:
            attrs = _parse_attrs(entry.group("attrs") or "")
            pinned = str(attrs.get("pinned", "")).lower() in {"yes", "true", "1"}
            wf.entries.append({
                "id": entry.group("id"),
                "section": section or "Findings",
                "text": entry.group("text").strip(),
                "pinned": pinned,
                "source": attrs.get("source", ""),
                "status": attrs.get("status", ""),
                "kind": attrs.get("kind", ""),
            })
    return wf


def load(principal: str, session_id: str) -> WorkingFile:
    """Read one working file; a missing file is an empty notebook."""
    path_ = path(principal, session_id)
    try:
        text = path_.read_text(encoding="utf-8")
    except OSError:
        return WorkingFile(session_id=_safe_key(session_id) or "default")
    wf = parse(text)
    if not wf.session_id:
        wf.session_id = _safe_key(session_id) or "default"
    return wf


def save(principal: str, session_id: str, wf: WorkingFile, *,
         max_chars: Optional[int] = None) -> WorkingFile:
    """Trim to budget, then write atomically; return the written notebook."""
    wf.session_id = _safe_key(session_id) or "default"
    trim(wf, max_chars=max_chars)
    paths.write_private(path(principal, session_id), wf.render())
    return wf


def trim(wf: WorkingFile, *, max_chars: Optional[int] = None) -> int:
    """Drop oldest non-pinned entries until the render fits; pinned never drop.

    Returns the number of entries removed.
    """
    if max_chars is None:
        max_chars = budget_chars()
    removed = 0
    while len(wf.render(stamp=False)) > max_chars:
        victim = next((e for e in wf.entries if not e["pinned"]), None)
        if victim is None:
            break  # only pinned entries remain; never trim them
        wf.entries.remove(victim)
        removed += 1
    return removed


def budget_chars() -> int:
    raw = os.environ.get("FREEDA_WORKING_BUDGET_CHARS")
    try:
        return max(200, int(raw)) if raw else DEFAULT_MAX_CHARS
    except (TypeError, ValueError):
        return DEFAULT_MAX_CHARS


# --------------------------------------------------------------------------- operations

def add(principal: str, session_id: str, section: str, text: str, *,
        pin: Optional[bool] = None, source: str = "", status: str = "",
        kind: str = "") -> dict[str, Any]:
    with _LOCK:
        wf = load(principal, session_id)
        entry = wf.add(section, text, pin=pin, source=source, status=status, kind=kind)
        save(principal, session_id, wf)
        return entry


def update(principal: str, session_id: str, entry_id: str, **fields: Any
           ) -> Optional[dict[str, Any]]:
    with _LOCK:
        wf = load(principal, session_id)
        entry = wf.update(entry_id, **fields)
        if entry is not None:
            save(principal, session_id, wf)
        return entry


def remove(principal: str, session_id: str, entry_id: str) -> bool:
    with _LOCK:
        wf = load(principal, session_id)
        if not wf.remove(entry_id):
            return False
        save(principal, session_id, wf)
        return True


def clear(principal: str, session_id: str) -> None:
    with _LOCK:
        wf = WorkingFile(session_id=_safe_key(session_id) or "default")
        save(principal, session_id, wf)


def get_text(principal: str, session_id: str, section: Optional[str] = None) -> str:
    wf = load(principal, session_id)
    if section:
        wanted = _canonical_section(section)
        entries = wf.in_section(wanted)
        if not entries:
            return f"no entries in {wanted}"
        return "\n".join(f"[{e['id']}] {e['text']}" for e in entries)
    if wf.is_empty():
        return "working memory is empty"
    # Tool output: the section body without the file-level meta line.
    body = [line for line in wf.render().splitlines()
            if not line.startswith("<!--") and not line.startswith("# ")]
    return "\n".join(body).strip()


# --------------------------------------------------------------------------- turn block

def block_budget_chars() -> int:
    raw = os.environ.get("FREEDA_WORKING_BLOCK_CHARS")
    try:
        return max(200, int(raw)) if raw else DEFAULT_BLOCK_CHARS
    except (TypeError, ValueError):
        return DEFAULT_BLOCK_CHARS


def render_block(wf: WorkingFile, *, max_chars: Optional[int] = None) -> str:
    """The ``[Working memory]`` block for a turn, or ``""`` when empty.

    Sections are added highest-priority first (Goal, pinned Decisions, pinned
    Constraints, Open items, then Findings and Refs), so when the block hits its
    cap the least important sections are the ones left out. Pinned entries are
    never dropped.
    """
    if wf.is_empty():
        return ""
    cap = max_chars if max_chars is not None else block_budget_chars()
    lines = ["[Working memory]"]

    def fits(extra: list[str]) -> bool:
        return len("\n".join(lines + extra)) <= cap

    def append(label: str, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        block = [f"{label}:"] + [f"- {e['text']}" for e in entries]
        if fits(block):
            lines.extend(block)

    goal = wf.in_section("Goal")
    if goal:
        line = f"Goal: {goal[0]['text']}"
        if fits([line]):
            lines.append(line)

    def append_pinned(label: str, entries: list[dict[str, Any]]) -> None:
        # Pinned entries are never dropped, even if they alone exceed the cap.
        if not entries:
            return
        lines.append(f"{label}:")
        lines.extend(f"- {e['text']}" for e in entries)

    append_pinned("Decisions (pinned)",
                  [e for e in wf.in_section("Decisions") if e["pinned"]])
    append_pinned("Constraints (pinned)",
                  [e for e in wf.in_section("Constraints") if e["pinned"]])
    append("Open items",
           [e for e in wf.in_section("Open items")
            if str(e.get("status") or "open").lower() != "done"])
    append("Findings", list(reversed(wf.in_section("Findings")))[:8])
    append("Refs", list(reversed(wf.in_section("Refs")))[:6])
    return "\n".join(lines) if len(lines) > 1 else ""


def _signature(wf: WorkingFile) -> str:
    import hashlib

    return hashlib.sha1(wf.render(stamp=False).encode("utf-8")).hexdigest()


def turn_block(principal: str, session_id: str, *, segment: str = "") -> str:
    """The working block to append to this turn, or ``""`` when nothing changed.

    Renders only when the notebook changed since it was last injected for this
    ``(principal, session)`` or the segment is new (spec §3.2 rule 5), so a
    stable conversation does not pay for the same block twice.
    """
    wf = load(principal, session_id)
    key = (str(principal or "owner"), str(session_id or ""))
    if wf.is_empty():
        _INJECTED.pop(key, None)
        return ""
    sig = _signature(wf)
    with _LOCK:
        if _INJECTED.get(key) == (sig, segment):
            return ""
        _INJECTED[key] = (sig, segment)
    return render_block(wf)


def reset_injection_state() -> None:
    """Forget what was last injected (used by tests and on a hard reset)."""
    _INJECTED.clear()


def handover_contributions(principal: str, session_id: str) -> dict[str, Any]:
    """Working entries that must survive a compaction, for the hand-over block.

    Pinned Decisions and Constraints verbatim; Open items that are still open.
    Returns ``{}`` when the notebook is empty.
    """
    wf = load(principal, session_id)
    if wf.is_empty():
        return {}
    goal = wf.in_section("Goal")
    return {
        "goal": goal[0]["text"] if goal else "",
        "decisions": [e["text"] for e in wf.in_section("Decisions") if e["pinned"]],
        "constraints": [e["text"] for e in wf.in_section("Constraints") if e["pinned"]],
        "open_items": [e["text"] for e in wf.in_section("Open items")
                       if str(e.get("status") or "open").lower() != "done"],
    }


def archive(principal: str, session_id: str) -> Optional[Path]:
    """Move the live notebook to ``working/archive/<sid>-<ts>.md``; return the path."""
    src = path(principal, session_id)
    if not src.exists():
        return None
    stamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%dT%H%M%S")
    dest = working_dir(principal) / "archive" / f"{src.stem}-{stamp}.md"
    paths.ensure_private_dir(dest.parent)
    try:
        dest.write_bytes(src.read_bytes())
        os.chmod(dest, 0o600)
    except OSError:
        return None
    clear(principal, session_id)
    return dest


def import_legacy(principal: str, session_id: str) -> int:
    """Import the pre-M0 global notebook once; leave it untouched.

    Each ``- line`` becomes a Findings entry in the target session's file. The
    import happens only when the target file does not exist yet, so it runs at
    most once per session. Returns the number of entries imported.
    """
    target = path(principal, session_id)
    if target.exists():
        return 0
    legacy = legacy_path()
    try:
        raw = legacy.read_text(encoding="utf-8")
    except OSError:
        return 0
    lines: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped == LEGACY_HEADER:
            continue
        if stripped.startswith(LEGACY_MARKER_PREFIX):
            continue
        if stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            text = stripped[2:].strip()
            if text:
                lines.append(text)
    if not lines:
        return 0
    wf = WorkingFile(session_id=_safe_key(session_id) or "default",
                     title="imported notes")
    for text in lines:
        wf.add("Findings", text, source="legacy")
    save(principal, session_id, wf)
    return len(lines)
