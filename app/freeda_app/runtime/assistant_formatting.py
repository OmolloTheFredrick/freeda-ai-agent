"""Markdown and speech rendering for one Freeda turn.

Pure text processing extracted from :mod:`freeda_app.runtime.assistant`: GFM
table/list spacing for the webview HTML, and the flattened form that goes to
the speech synthesizer. No turn state lives here; the assistant imports these
helpers back.
"""
from __future__ import annotations

import functools
import re

import markdown as md_lib
import html as html_lib

M = re.compile(r"[*`#>]+")
D = re.compile(r"^\s*(?:\d+[.)]|[-•])\s*")

# ---------------------------------------------------------------------------
# Markdown / speech helpers
# ---------------------------------------------------------------------------
# A GFM table delimiter row: only pipes, dashes, colons and spaces.
_TABLE_DELIMITER = re.compile(r"[|\-:\s]+")
# A GFM list item: a bullet or an ordered marker, with its leading indent.
_LIST_ITEM = re.compile(r"^(\s*)(?:[*+-]|\d+[.)])\s+")
# Only a bullet or an ordered list that starts at 1 may interrupt a paragraph.
_LIST_INTERRUPT = re.compile(r"^\s*(?:[*+-]|1[.)])\s+")


def _spaced_tables(text: str) -> str:
    """Give a GFM table the blank line Python-Markdown's extension needs.

    GFM lets a table header follow a text line directly, but the ``tables``
    extension only starts a table at a block boundary, so a header row that
    follows a paragraph is swallowed into it and the surface shows the raw
    ``| a | b |`` pipes. Insert a blank line before such a header.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    in_code = False
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        prev = out[-1] if out else ""
        if (prev.strip() and "|" in line and "|" in nxt and "-" in nxt
                and _TABLE_DELIMITER.fullmatch(nxt.strip())):
            out.append("")
        out.append(line)
    return "\n".join(out)


def _list_markers(text: str) -> str:
    """Rewrite ``1) item`` to ``1. item``.

    GFM accepts both ordered markers, but Python-Markdown only recognizes the
    dot, so a ``1)`` list would otherwise render as plain prose.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    in_code = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        marker = re.match(r"^(\s*)(\d+)\)\s+", line)
        out.append(f"{marker.group(1)}{marker.group(2)}. " + line[marker.end():]
                   if marker else line)
    return "\n".join(out)


def _spaced_lists(text: str) -> str:
    """Give a list the blank line Python-Markdown needs to start it.

    Like tables, a list that interrupts a paragraph (``Steps:\\n1. first``) is
    only recognized at a block boundary, so the surface showed the raw
    ``- one`` / ``1. first`` markers. GFM lets a bullet, or an ordered list
    that starts at 1, interrupt a paragraph; insert the blank line it needs.
    A continuation line belongs to the open list, so it does not count as a
    paragraph for the next item.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    in_code = False
    in_list = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        if _LIST_ITEM.match(line):
            if not in_list and out and out[-1].strip() and _LIST_INTERRUPT.match(line):
                out.append("")
            in_list = True
        elif line.strip() and not line[0].isspace():
            in_list = False  # a paragraph or heading closes the list block
        out.append(line)
    return "\n".join(out)


def _nested_lists(text: str) -> str:
    """Re-indent nested list items to Python-Markdown's ``tab_length`` (4).

    GFM nests on the marker width (2 spaces for ``- ``), but Python-Markdown's
    default needs 4, so a 2-space nested item was flattened into a sibling.
    Map each item's indent to its depth in the current list block times 4.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    stack: list[int] = []
    in_code = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            stack.clear()
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        item = _LIST_ITEM.match(line)
        if item:
            indent = len(item.group(1))
            while stack and indent < stack[-1]:
                stack.pop()
            if not stack or indent > stack[-1]:
                stack.append(indent)
            out.append(" " * ((len(stack) - 1) * 4) + line[indent:])
        else:
            if line.strip() and not line[0].isspace():
                stack.clear()  # a paragraph or heading ends the list block
            out.append(line)
    return "\n".join(out)


@functools.lru_cache(maxsize=2048)
def _to_html(text: str) -> str:
    return md_lib.markdown(
        _nested_lists(_spaced_lists(_spaced_tables(_list_markers(text)))),
        extensions=["fenced_code", "tables"])


_EMOJI = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0001F1E6-\U0001F1FF"
    "\uFE0F\u200D\u2022"
    "]+"
)


def _to_speech(text: str) -> str:
    """Turn a Markdown reply into clean prose for the TTS engines."""
    text = text or ""
    text = re.sub(r"(?s)```.*?```", " ", text)
    text = re.sub(r"(?s)~~~.*?~~~", " ", text)
    text = re.sub(r"(?m)^[ \t]*(?:```|~~~).*$", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?is)<(?:script|style)\b.*?</(?:script|style)>", " ", text)
    text = re.sub(r"<[A-Za-z/][^>]*>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"(?m)^\s*\[[^\]]+\]:\s*\S+.*$", " ", text)
    text = re.sub(r"(?i)<(?:https?://|mailto:)[^>]+>", " ", text)
    text = re.sub(r"(?i)\b(?:https?://|ftp://|www\.)[^\s<>()]*[^\s<>().,;:!?]", " ", text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^\s*>\s?", "", text)
    text = re.sub(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+", "", text)
    text = re.sub(r"(?m)^\s*(?:[-*_]\s*){3,}$", " ", text)
    text = re.sub(r"(?m)^\s*\|?[\s:|-]*-{3,}[\s:|-]*\|?\s*$", " ", text)
    text = text.replace("|", " ")
    text = re.sub(r"[*_`~]+", " ", text)
    text = _EMOJI.sub(" ", text)
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" :;-")
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text


def cl(t, n=96):
    t = D.sub("", t); t = M.sub("", t); t = re.sub(r"\s+", " ", t).strip(" :-")
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"

