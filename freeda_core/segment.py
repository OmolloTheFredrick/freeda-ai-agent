"""Freeda's own journal-style segment files (Phase 5, spec C2/§12.3).

PyClaw's ``Session.save`` writes a single JSON object, so it cannot back a
rotation. Every segment Freeda writes uses its own serializer: a journal, one
JSON record per line, with a header record then one record per turn::

    {"type": "segment", "version": 1, "session": "...", "index": 2, "created": ...}
    {"type": "turn", "seq": 41, "role": "user", "content": "...", "ts": ...}

Turn sequence numbers continue across segments (§20.5): a pointer range written
as ``sid#segN#41-44`` still points at the same turns after a rotation. The
files live under the principal's root, never inside PyClaw's session directory::

    <home>/principals/<pid>/segments/<stem>/<stem>.seg<N>.jsonl

Writing is atomic (temp file + ``os.replace``) so a crash never leaves a
half-written segment, and a rotation that crashes before the index swap leaves
the old segment untouched.

Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from . import inject, paths, redact, session_model

SEGMENT_VERSION = 1

_SEG_RE = re.compile(r"^seg(?P<index>\d+)$")


def safe_stem(session: str) -> str:
    """A filesystem-safe stem for a session id (opaque hashes stay as-is)."""
    safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                   for c in str(session or ""))
    return safe or "session"


def segments_dir(principal: str, session: str) -> Path:
    return paths.principal_root(str(principal or session_model.OWNER)) / "segments" / safe_stem(session)


def segment_filename(session: str, index: int) -> str:
    return f"{safe_stem(session)}.seg{int(index)}.jsonl"


def segment_path(principal: str, session: str, index: int) -> Path:
    return segments_dir(principal, session) / segment_filename(session, index)


def list_segments(principal: str, session: str) -> list[Path]:
    """Every segment on disk for a session, oldest (lowest index) first."""
    directory = segments_dir(principal, session)
    try:
        entries = [p for p in directory.iterdir() if p.is_file()]
    except OSError:
        return []
    found: list[tuple[int, Path]] = []
    for path in entries:
        match = re.match(rf"^{re.escape(safe_stem(session))}\.seg(\d+)\.jsonl$",
                         path.name)
        if match:
            found.append((int(match.group(1)), path))
    found.sort()
    return [path for _, path in found]


def next_index(principal: str, session: str) -> int:
    existing = list_segments(principal, session)
    return (index_of(existing[-1].name) + 1) if existing else 1


def index_of(name: str) -> int:
    match = _SEG_RE.search(str(name).rsplit(".", 1)[0].rsplit(".", 1)[-1])
    return int(match.group("index")) if match else 0


# --------------------------------------------------------------------------- records

def _segment_header(*, session: str, index: int, created: Optional[float],
                    extra: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    header: dict[str, Any] = {
        "type": "segment", "version": SEGMENT_VERSION, "session": str(session),
        "index": int(index), "created": int(created if created is not None else time.time()),
    }
    for key, value in (extra or {}).items():
        header.setdefault(key, value)
    return header


def normalise_turn(turn: Mapping[str, Any], seq: int) -> dict[str, Any]:
    """A stored turn record: redacted content, tokens and pins kept."""
    content, _ = redact.redact(str(turn.get("content") or ""))
    role = str(turn.get("role") or "")
    if role == "user":
        # Keep only what the owner wrote: the retrieved-memory, working and
        # hand-over blocks are injected for one turn, not part of the record.
        content = inject.request(content)
    record: dict[str, Any] = {
        "type": "turn", "seq": int(seq),
        "role": role,
        "content": content,
        "ts": int(turn.get("ts") or 0),
    }
    tools = turn.get("tools")
    if tools:
        record["tools"] = list(tools)
    if turn.get("tool_output"):
        record["tool_output"] = True
    if turn.get("pinned"):
        record["pinned"] = True
    if turn.get("truncated"):
        record["truncated"] = True
    return record


def render(turns: Iterable[Mapping[str, Any]], *, seq_base: int = 0) -> str:
    """Serialize turn records to the journal text (no header)."""
    lines: list[str] = []
    for offset, turn in enumerate(turns):
        seq = int(turn.get("seq") if turn.get("seq") is not None else seq_base + offset)
        lines.append(json.dumps(normalise_turn(turn, seq), ensure_ascii=False))
    return "\n".join(lines)


def write_segment(path: Path, *, session: str, index: int,
                  turns: Iterable[Mapping[str, Any]], created: Optional[float] = None,
                  seq_base: int = 0, extra: Optional[Mapping[str, Any]] = None) -> Path:
    """Write a whole segment atomically and return its path.

    The header carries the session and segment index; each turn keeps its
    sequence number. Content is redacted on the way in, so a segment on disk
    carries no secret the archive would not also carry.
    """
    header = _segment_header(session=session, index=index, created=created, extra=extra)
    body = render(turns, seq_base=seq_base)
    text = json.dumps(header, ensure_ascii=False) + "\n"
    if body:
        text += body + "\n"
    return paths.write_private(Path(path), text)


def append_turn(path: Path, turn: Mapping[str, Any], *, seq: int) -> None:
    """Append one turn record to an existing segment (the live tail)."""
    path = Path(path)
    paths.ensure_private_dir(path.parent)
    line = json.dumps(normalise_turn(turn, seq), ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def read_segment(path: Path) -> dict[str, Any]:
    """Return ``{"meta": {...}, "turns": [...]}`` for one segment file."""
    meta: dict[str, Any] = {}
    turns: list[dict[str, Any]] = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"meta": meta, "turns": turns}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("type") == "segment" and not meta:
            meta = record
        elif record.get("type") == "turn":
            turns.append(record)
    return {"meta": meta, "turns": turns}


def read_turns(path: Path) -> list[dict[str, Any]]:
    return read_segment(path)["turns"]


def all_turns(principal: str, session: str) -> list[dict[str, Any]]:
    """Every turn across the session's segments, in sequence order."""
    turns: list[dict[str, Any]] = []
    for path in list_segments(principal, session):
        turns.extend(read_turns(path))
    turns.sort(key=lambda t: int(t.get("seq") or 0))
    return turns


def last_seq(principal: str, session: str) -> int:
    turns = all_turns(principal, session)
    return int(turns[-1]["seq"]) if turns else -1
