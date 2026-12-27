"""Recognise and strip the context Freeda injects into a user turn.

Automatic retrieval (``[Relevant memory]``) and the working notebook
(``[Working memory]``) are appended to the user input so the model sees them,
and a compaction hand-over can prefix it. They are per-turn data, not words the
owner wrote. Anything that records, recalls, lists or displays a user turn must
strip them first; otherwise the block is persisted, shown back to the owner on
the next open, and injected a second time the next turn.

Standard library only.
"""
from __future__ import annotations

import re

#: Headings Freeda injects. Matched at the start of a line.
HEADINGS = (
    "Relevant memory",
    "Working memory",
    r"Handover from previous segment[^\]]*",
)

_HEADING_RE = re.compile(
    r"(?im)^[ \t]*\[(?:" + "|".join(HEADINGS) + r")\][ \t]*$")

#: A leading hand-over heading (the body follows it).
_HANDOVER_RE = re.compile(
    r"(?is)^[ \t]*\[Handover from previous segment[^\]]*\][^\n]*\n?")

#: A blank line: the hand-over body is written with single newlines between
#: its parts, and the caller separates it from the request with blank lines.
_BLANK_RE = re.compile(r"\n[ \t]*\n+")


def has_injected(text: str) -> bool:
    """True when ``text`` carries any injected heading."""
    return bool(_HEADING_RE.search(str(text or "")))


def split_authored(text: str) -> str:
    """Everything before the first injected block (the owner's own words)."""
    body = str(text or "")
    match = _HEADING_RE.search(body)
    return body[:match.start()] if match else body


def strip(text: str) -> str:
    """The owner's own words, with the appended blocks removed."""
    return split_authored(text).strip()


def request(text: str) -> str:
    """The owner's request: blocks stripped and a leading hand-over dropped.

    A hand-over is a whole leading section, not part of the request, so it is
    removed as well. A turn without one is returned like :func:`strip`.
    """
    body = str(text or "")
    match = _HANDOVER_RE.match(body)
    if match:
        rest = _BLANK_RE.split(body[match.end():], maxsplit=1)
        body = rest[1] if len(rest) > 1 else ""
    return strip(body)