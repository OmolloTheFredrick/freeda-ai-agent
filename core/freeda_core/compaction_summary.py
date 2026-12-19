"""Summary and hand-over construction for compaction.

Pure text processing extracted from :mod:`freeda_core.compaction`: parsing
and composing the structured summary, the heuristic fallback, the transcript
renderer, the model-call wrapper and the hand-over block builder. The window
sizing helpers live here because the summary layer owns the sizes it writes
to; compaction imports everything back and re-exports it.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

HANDOVER_RATIO = 0.15
SUMMARISER_TIMEOUT = 20.0
HANDOVER_FLOOR_CHARS = 6000
HANDOVER_MAX_CHARS = 20_000
DEFAULT_WINDOW = 32_768


def _window(provider: str, model: str) -> int:
    try:
        from . import models

        return int(models.window(provider, model))
    except Exception:  # noqa: BLE001 - sizing must never be fatal
        return DEFAULT_WINDOW


def handover_cap(provider: str = "", model: str = "") -> int:
    """Character cap for the hand-over block (~15% of the real window)."""
    window = _window(provider, model) if (provider or model) else DEFAULT_WINDOW
    derived = int(window * HANDOVER_RATIO * 4)  # ~4 chars per token
    return max(HANDOVER_FLOOR_CHARS, min(HANDOVER_MAX_CHARS, derived))


# --------------------------------------------------------------------------- summaries

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "goal": ("goal", "objective"),
    "decisions": ("decisions", "decision", "decided"),
    "constraints": ("constraints", "constraint", "requirements", "rules"),
    "open_items": ("open items", "open", "todo", "todos", "next steps", "pending"),
    "files": ("files touched", "files", "file"),
}


def _heading_key(text: str) -> Optional[str]:
    name = str(text or "").strip().strip("*# ").rstrip(":").strip().lower()
    if not name:
        return None
    for key, names in _SECTION_ALIASES.items():
        if name in names:
            return key
    return None


def _split_heading(line: str) -> tuple[Optional[str], str]:
    """``(section_key, inline_text)`` for a heading line, else ``(None, "")``."""
    stripped = line.strip()
    if not stripped:
        return None, ""
    markdown = re.match(r"^#{1,6}\s*(.+?):?\s*$", stripped)
    if markdown:
        key = _heading_key(markdown.group(1))
        if key:
            return key, ""
    inline = re.match(r"^\**([A-Za-z][A-Za-z ]{1,22}?)\**:\s*(.*)$", stripped)
    if inline:
        key = _heading_key(inline.group(1))
        if key:
            return key, inline.group(2)
    return None, ""


def _bullets(lines: Iterable[str]) -> list[str]:
    out: list[str] = []
    for raw in lines:
        text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s*", "", str(raw)).strip()
        if text:
            out.append(text)
    return out


def parse_summary(text: str) -> dict[str, Any]:
    """Parse a summariser's headed text into the structured block."""
    result: dict[str, Any] = {"goal": "", "decisions": [], "constraints": [],
                              "open_items": [], "files": []}
    current: Optional[str] = None
    buffer: list[str] = []

    def flush() -> None:
        if current and buffer:
            _assign(result, current, buffer)

    for line in str(text or "").splitlines():
        heading, inline = _split_heading(line)
        if heading is not None:
            flush()
            current, buffer = heading, ([inline] if inline else [])
            continue
        if current is None:
            continue
        buffer.append(line)
    flush()
    return result


def _assign(result: dict[str, Any], key: str, lines: list[str]) -> None:
    if key == "files":
        text = " ".join(l.strip() for l in lines if l.strip())
        result["files"].extend(p.strip() for p in re.split(r"[,\n]", text) if p.strip())
    elif key in ("decisions", "constraints", "open_items"):
        result[key].extend(_bullets(lines))
    else:
        result[key] = " ".join(l.strip() for l in lines if l.strip()).strip()


_PATH_RE = re.compile(r"(?:~?/[\w./-]{2,}|[\w-]+\.(?:py|js|ts|tsx|md|json|toml|yaml|yml|sh|sql))")


def heuristic_summary(turns: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """A deterministic digest used when no model summary is available.

    The digest keeps the older turns' text, so a planted fact stays findable by
    summary recall even when the model never ran.
    """
    goal = ""
    files: list[str] = []
    digest_lines: list[str] = []
    for turn in turns:
        text = " ".join(str(turn.get("content") or "").split())
        if not text:
            continue
        if not goal and str(turn.get("role")) == "user":
            goal = text[:200]
        digest_lines.append(text)
        for match in _PATH_RE.findall(text):
            if match not in files:
                files.append(match)
    body = "\n".join(digest_lines)
    if len(body) > 4000:
        body = body[:2000] + "\n...\n" + body[-2000:]
    return {"goal": goal, "decisions": [], "constraints": [], "open_items": [],
            "files": files[:20], "digest": body, "ok": True}


def render_transcript(turns: Sequence[Mapping[str, Any]], *, max_chars: int = 24_000) -> str:
    names = {"user": "User", "assistant": "Assistant", "tool": "Tool"}
    lines = [f"{names.get(str(t.get('role')), str(t.get('role') or 'Turn'))}: "
             f"{str(t.get('content') or '').strip()}" for t in turns]
    text = "\n\n".join(lines)
    if len(text) > max_chars:
        half = max_chars // 2
        text = text[:half] + "\n... [middle omitted] ...\n" + text[-half:]
    return text


def _run_with_timeout(func: Callable[[str], str], argument: str,
                      timeout: Optional[float]) -> str:
    if not timeout or timeout <= 0:
        return func(argument)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(func, argument)
        return future.result(timeout=timeout)


def summarise_turns(turns: Sequence[Mapping[str, Any]],
                    summariser: Optional[Callable[[str], str]] = None, *,
                    timeout: Optional[float] = SUMMARISER_TIMEOUT) -> dict[str, Any]:
    """Summarise older turns; never raises.

    Without a summariser (or when one fails) the deterministic digest is used
    and ``ok`` is ``False`` on a real failure, so the caller can retry later.
    """
    digest = heuristic_summary(turns)
    if summariser is None:
        return digest
    try:
        text = _run_with_timeout(summariser, render_transcript(turns), timeout)
    except FutureTimeout:
        digest["ok"] = False
        digest["error"] = "summary timeout"
        return digest
    except Exception as exc:  # noqa: BLE001 - summariser failure is expected
        digest["ok"] = False
        digest["error"] = f"{type(exc).__name__}: {exc}"
        return digest
    if not str(text or "").strip():
        digest["ok"] = False
        digest["error"] = "empty summary"
        return digest
    parsed = parse_summary(text)
    parsed["body"] = str(text).strip()
    parsed["digest"] = digest["digest"]
    if not parsed.get("goal"):
        parsed["goal"] = digest["goal"]
    if not parsed.get("files"):
        parsed["files"] = digest["files"]
    parsed["ok"] = True
    return parsed


def compose_body(structured: Mapping[str, Any]) -> str:
    """The archive summary body: headings plus the digest for recall."""
    parts: list[str] = []
    if structured.get("body"):
        parts.append(str(structured["body"]))
        if structured.get("digest"):
            parts.append("Digest:\n" + str(structured["digest"]))
        return "\n\n".join(parts).strip()
    if structured.get("goal"):
        parts.append(f"Goal: {structured['goal']}")
    for key, label in (("decisions", "Decisions"), ("constraints", "Constraints"),
                       ("open_items", "Open items")):
        items = list(structured.get(key) or [])
        if items:
            parts.append(label + ":\n" + "\n".join(f"- {item}" for item in items))
    if structured.get("files"):
        parts.append("Files touched: " + ", ".join(str(f) for f in structured["files"]))
    if structured.get("digest"):
        parts.append("Digest:\n" + str(structured["digest"]))
    return "\n".join(parts).strip()


# --------------------------------------------------------------------------- hand-over

def _render_handover(*, segment_name: str, date: str, goal: str,
                     decisions: Sequence[str], constraints: Sequence[str],
                     open_items: Sequence[str], files: Sequence[str],
                     tail: Sequence[Mapping[str, Any]], pointers: Sequence[str],
                     note: str = "") -> str:
    def bullets(items: Sequence[str]) -> str:
        return "\n".join(f"- {item}" for item in items)

    parts = [f"[Handover from previous segment {segment_name}, {date}]"]
    if goal:
        parts.append(f"Goal: {goal}")
    if decisions:
        parts.append("Decisions (pinned):\n" + bullets(decisions))
    if constraints:
        parts.append("Constraints (pinned):\n" + bullets(constraints))
    if open_items:
        parts.append("Open items:\n" + bullets(open_items))
    if files:
        parts.append("Files touched: " + ", ".join(str(f) for f in files))
    if tail:
        names = {"user": "User", "assistant": "Assistant", "tool": "Tool"}
        lines = [f"{names.get(str(t.get('role')), 'Turn')}: "
                 f"{' '.join(str(t.get('content') or '').split())}" for t in tail]
        parts.append("Recent tail:\n" + "\n".join(lines))
    if pointers:
        parts.append("Recall pointers: " + "; ".join(str(p) for p in pointers)
                     + "; use session_recall to expand.")
    if note:
        parts.append(note)
    return "\n".join(parts) + "\n"


def build_handover(*, segment_name: str, date: str = "", goal: str = "",
                   decisions: Sequence[str] = (), constraints: Sequence[str] = (),
                   open_items: Sequence[str] = (), files: Sequence[str] = (),
                   tail: Sequence[Mapping[str, Any]] = (),
                   pointers: Sequence[str] = (), cap_chars: Optional[int] = None,
                   provider: str = "", model: str = "") -> str:
    """The Appendix E block, capped, dropping older tail then files then open items.

    Pinned decisions and constraints are never dropped; if they alone exceed the
    cap the block says so and points at ``session_read``.
    """
    if not date:
        date = time.strftime("%Y-%m-%d", time.localtime())
    cap = cap_chars if cap_chars is not None else handover_cap(provider, model)

    def assemble(tail_items: Sequence[Mapping[str, Any]], with_files: bool,
                 with_open: bool) -> str:
        return _render_handover(
            segment_name=segment_name, date=date, goal=goal,
            decisions=list(decisions), constraints=list(constraints),
            open_items=list(open_items) if with_open else [],
            files=list(files) if with_files else [],
            tail=tail_items, pointers=list(pointers))

    tail_list = list(tail)
    block = assemble(tail_list, True, True)
    if len(block) <= cap:
        return block
    # Drop order: older tail turns, then the file list, then open items.
    while tail_list and len(assemble(tail_list, True, True)) > cap:
        tail_list = tail_list[1:]
    if len(assemble(tail_list, True, True)) <= cap:
        return assemble(tail_list, True, True)
    if len(assemble(tail_list, False, True)) <= cap:
        return assemble(tail_list, False, True)
    if len(assemble(tail_list, False, False)) <= cap:
        return assemble(tail_list, False, False)
    note = ("Pinned items exceed the hand-over cap; use session_read on the "
            "recall pointers to expand.")
    return assemble([], False, False).rstrip() + "\n" + note + "\n"

