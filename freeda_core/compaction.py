"""Compaction and hand-over (Phase 5, spec §12 and §20.4).

Goal: keep each segment inside a reasonable window, in rare big steps, so the
local model's prefix (and KV cache) stays warm between compactions.

The procedure is cheapest first (§12.2):

1. trim old tool outputs;
2. summarise the older turns into a structured block, keeping the recent tail
   verbatim;
3. copy pinned decisions and constraints through verbatim -- they are never
   summarised away;
4. write the new segment file first, then swap ``active_segment`` atomically
   (a temp file plus ``os.replace``); the old segment stays immutable;
5. record a compaction in the index and a summary row in ``archive.db`` with
   ``turn_from``/``turn_to`` pointers.

The hand-over block (§12.3 / Appendix E) is built here and prepended to the
first turn of a new segment; it carries the newest summary, the pinned items,
recall pointers (§20.4) and a short recent tail, capped from the model's real
window. A summariser failure never delays a turn: the segment is written with
the trimmed tail and the model summary is retried in the background.

Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from . import archive, segment, session_model

# --------------------------------------------------------------------------- config

DEFAULT_THRESHOLD = 0.70
DEFAULT_TARGET = 0.30
DEFAULT_TURN_CAP = 160
HANDOVER_RATIO = 0.15
#: The existing code-backend hand-over cap; a window-derived cap never shrinks it.
HANDOVER_FLOOR_CHARS = 6000
DEFAULT_WINDOW = 32_768
#: A hard ceiling on live context, whatever the window, so a 1M-token model does
#: not wait until 70% (~700k tokens) to rotate. ``FREEDA_COMPACT_ABS_TOKENS``
#: overrides it; ``0`` disables it.
DEFAULT_ABS_TOKENS = 120_000
#: A cap on the block when the model window is unknown.
HANDOVER_MAX_CHARS = 20_000
#: Model summary timeout, when one is attempted inline.
SUMMARISER_TIMEOUT = 20.0

#: Below this many turns there is nothing worth summarising; rotate verbatim.
MIN_SUMMARISE_TURNS = 6


def threshold() -> float:
    try:
        return float(os.environ.get("FREEDA_COMPACT_THRESHOLD", str(DEFAULT_THRESHOLD)))
    except ValueError:
        return DEFAULT_THRESHOLD


def target() -> float:
    try:
        return float(os.environ.get("FREEDA_COMPACT_TARGET", str(DEFAULT_TARGET)))
    except ValueError:
        return DEFAULT_TARGET


def turn_cap() -> int:
    try:
        return int(os.environ.get("FREEDA_COMPACT_TURN_CAP", str(DEFAULT_TURN_CAP)))
    except ValueError:
        return DEFAULT_TURN_CAP


def compact_model() -> str:
    return str(os.environ.get("FREEDA_COMPACT_MODEL", "")).strip()


def abs_tokens() -> int:
    """The absolute live-context ceiling, whatever the model window (0 = off)."""
    try:
        return max(0, int(os.environ.get("FREEDA_COMPACT_ABS_TOKENS",
                                         str(DEFAULT_ABS_TOKENS))))
    except (TypeError, ValueError):
        return DEFAULT_ABS_TOKENS


# --------------------------------------------------------------------------- trigger

def _window(provider: str, model: str) -> int:
    try:
        from . import models

        return int(models.window(provider, model))
    except Exception:  # noqa: BLE001 - sizing must never be fatal
        return DEFAULT_WINDOW


def usage_percent(provider: str, model: str, used_tokens: int) -> float:
    """Percent of the model's window used, clamped to ``[0, 100]``."""
    limit = _window(provider, model)
    if limit <= 0:
        return 0.0
    return max(0.0, min(100.0, (int(used_tokens or 0) / limit) * 100.0))


def should_compact(provider: str, model: str, used_tokens: int,
                   turn_count: int = 0, *, threshold_pct: Optional[float] = None,
                   cap: Optional[int] = None,
                   abs_tokens_limit: Optional[int] = None) -> bool:
    """True when the window is past the threshold, the absolute ceiling is hit,
    or the turn cap is reached.

    ``abs_tokens_limit`` (default :func:`abs_tokens`) is a fixed ceiling that
    binds even on a very large window, so compaction stays rare but bounded.
    """
    limit = threshold_pct if threshold_pct is not None else threshold() * 100.0
    if usage_percent(provider, model, used_tokens) >= limit:
        return True
    ceiling = abs_tokens_limit if abs_tokens_limit is not None else abs_tokens()
    if ceiling and int(used_tokens or 0) >= ceiling:
        return True
    cap = cap if cap is not None else turn_cap()
    return bool(cap and turn_count >= cap)


def handover_cap(provider: str = "", model: str = "") -> int:
    """Character cap for the hand-over block (~15% of the real window)."""
    window = _window(provider, model) if (provider or model) else DEFAULT_WINDOW
    derived = int(window * HANDOVER_RATIO * 4)  # ~4 chars per token
    return max(HANDOVER_FLOOR_CHARS, min(HANDOVER_MAX_CHARS, derived))


# --------------------------------------------------------------------------- cheapest step 1

def _is_tool_output(turn: Mapping[str, Any]) -> bool:
    return bool(turn.get("tool_output")) or str(turn.get("role") or "") == "tool"


def trim_tool_outputs(turns: Sequence[Mapping[str, Any]], *,
                      keep_recent: int = 8, max_chars: int = 400) -> list[dict[str, Any]]:
    """Clip old tool outputs to ``max_chars`` (cheapest-first step 1).

    The most recent ``keep_recent`` turns are left whole; older tool outputs are
    truncated in place. Tool output is usually the bulk of the context, so this
    alone often reaches the target.
    """
    out: list[dict[str, Any]] = []
    cutoff = max(0, len(turns) - keep_recent)
    for index, turn in enumerate(turns):
        item = dict(turn)
        if index < cutoff and _is_tool_output(item):
            text = str(item.get("content") or "")
            if len(text) > max_chars:
                item["content"] = text[:max_chars].rstrip() + " ... [trimmed]"
                item["truncated"] = True
        out.append(item)
    return out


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


# --------------------------------------------------------------------------- index access

def _mod(session: str) -> Any:
    if str(session).startswith("c-"):
        from freeda_app.runtime import code_backend

        return code_backend
    from freeda_app.runtime import freeda_sessions

    return freeda_sessions


def _record(session: str) -> dict[str, Any]:
    try:
        return _mod(session).record(session) or {}
    except Exception:  # noqa: BLE001
        return {}


def _patch(session: str, **fields: Any) -> dict[str, Any]:
    try:
        return _mod(session).patch(session, **fields) or {}
    except Exception:  # noqa: BLE001
        return {}


def principal_of(session: str) -> str:
    return str(_record(session).get("principal") or session_model.OWNER)


def is_due(session: str) -> bool:
    return bool(_record(session).get("compact_due"))


def note_context(session: str, context: Optional[Mapping[str, Any]], *,
                 turn_count: Optional[int] = None, provider: str = "",
                 model: str = "") -> bool:
    """Record a turn's usage and flag the session compact-due at the threshold.

    Cheap and side-effect-light: it only sets a boolean on the index entry, so
    the (heavier) compaction runs at the next turn boundary.
    """
    if not session or not isinstance(context, Mapping) or not context:
        return False
    provider = provider or str(context.get("provider") or "")
    model = model or str(context.get("model") or "")
    limit = int(context.get("limit") or 0) or _window(provider, model)
    used = int(context.get("used") or 0)
    percent = context.get("percent")
    if percent is None and limit:
        percent = (used / limit) * 100.0
    due = False
    try:
        due = float(percent or 0.0) >= threshold() * 100.0
    except (TypeError, ValueError):
        due = False
    if not due:
        ceiling = abs_tokens()
        due = bool(ceiling and int(used or 0) >= ceiling)
    if not due and turn_count is not None:
        cap = turn_cap()
        due = bool(cap and turn_count >= cap)
    record = _record(session)
    # M1: track the usage percent and its per-turn delta so ``context_status``
    # can give an honest "about N turns" estimate instead of guessing.
    try:
        percent_value = float(percent or 0.0)
    except (TypeError, ValueError):
        percent_value = 0.0
    try:
        previous = float(record.get("last_percent") or 0.0)
    except (TypeError, ValueError):
        previous = 0.0
    delta = round(percent_value - previous, 2)
    if record.get("last_percent") != round(percent_value, 2):
        _patch(session, last_percent=round(percent_value, 2),
               last_delta=delta if percent_value >= previous else 0.0)
    if due and not record.get("compact_due"):
        _patch(session, compact_due=True)
        return True
    if not due and record.get("compact_due"):
        _patch(session, compact_due=False)
    return False


def stash_handover(session: str, text: str, *, segment_name: str) -> None:
    if not session:
        return
    _patch(session, handover={"segment": segment_name, "text": str(text or ""),
                              "pending": bool(str(text or "").strip()),
                              "built": int(time.time())})


def handover_for_session(session: str, *, consume: bool = False) -> str:
    """The pending hand-over text for a session (optionally clearing it)."""
    record = _record(session)
    handover = record.get("handover") or {}
    if not isinstance(handover, dict) or not handover.get("pending"):
        return ""
    text = str(handover.get("text") or "")
    if consume and text:
        handover = dict(handover, pending=False)
        _patch(session, handover=handover)
    return text


# --------------------------------------------------------------------------- pointers (§20.4)

def _segment_stem(name: str) -> str:
    base = str(name or "")
    return base[:-len(".jsonl")] if base.endswith(".jsonl") else base


def recall_pointers(session: str, record: Mapping[str, Any]) -> list[str]:
    """This session's segments with their turn ranges, plus a few siblings.

    Pointers cost little and are dropped last. Related sessions are the same
    project's most recent, up to three.
    """
    pointers: list[str] = []
    for compaction in record.get("compactions") or []:
        if not isinstance(compaction, dict):
            continue
        frm, to = str(compaction.get("from") or ""), str(compaction.get("to") or "")
        if frm and to:
            pointers.append(f"{session}#{_segment_stem(frm)}#..#{_segment_stem(to)}")
    project = str(record.get("project") or "")
    if project:
        try:
            from freeda_app.runtime import code_backend

            siblings = code_backend.conversation_ids_in(project, include_hidden=True)
            for conv in siblings[:3]:
                if conv != session:
                    pointers.append(f"{conv} (related session, same project)")
        except Exception:  # noqa: BLE001
            pass
    return pointers


# --------------------------------------------------------------------------- compaction

def _normalise(turns: Sequence[Mapping[str, Any]], *, seq_base: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    next_seq = seq_base
    for turn in turns:
        seq = turn.get("seq")
        item = dict(turn)
        if seq is None:
            item["seq"] = next_seq
        next_seq = int(item["seq"]) + 1
        out.append(item)
    return out


def compact_now(session: str, *, turns: Sequence[Mapping[str, Any]],
                principal: str = "", provider: str = "", model: str = "",
                pinned: Optional[Mapping[str, Any]] = None,
                summariser: Optional[Callable[[str], str]] = None,
                seq_base: Optional[int] = None, keep_recent: int = 8,
                background_summary: bool = False, ts: Optional[float] = None,
                turn_ids: Optional[Sequence[int]] = None,
                old_segment: str = "") -> dict[str, Any]:
    """Rotate one session's active segment: trim, summarise, write, swap.

    The new segment file is written before the index swap, so a crash in
    between leaves ``active_segment`` pointing at the intact old segment. A
    summariser failure is non-fatal: the trimmed tail is written and the model
    summary is retried in the background. ``old_segment`` names the segment the
    turns came from (the live transcript, for the first chat rotation).
    """
    now = int(ts if ts is not None else time.time())
    record = _record(session)
    principal = str(principal or record.get("principal") or session_model.OWNER)
    provider = provider or str(record.get("provider") or "")
    model = model or str(record.get("model") or "")
    if seq_base is None:
        existing = segment.last_seq(principal, session)
        seq_base = existing + 1 if existing >= 0 else 0

    normalised = _normalise(turns, seq_base=seq_base)
    trimmed = trim_tool_outputs(normalised, keep_recent=keep_recent)

    segments = [str(s) for s in (record.get("segments") or [])]
    old_name = str(old_segment or record.get("active_segment") or "")
    old_index = segment.index_of(old_name)
    if not old_index:
        old_index = len(segments)
    new_index = old_index + 1
    if not old_name:
        old_name = segment.segment_filename(session, old_index)
    new_name = segment.segment_filename(session, new_index)

    summarise = len(trimmed) > max(MIN_SUMMARISE_TURNS, keep_recent)
    if summarise:
        old_turns = trimmed[:-keep_recent] if keep_recent else trimmed
        tail = trimmed[-keep_recent:] if keep_recent else []
    else:
        old_turns, tail = [], trimmed

    pinned_map = dict(pinned) if isinstance(pinned, Mapping) else {}
    base_decisions = [str(x) for x in (pinned_map.get("decisions")
                                       or (record.get("pinned") or {}).get("decisions") or [])]
    base_constraints = [str(x) for x in (pinned_map.get("constraints")
                                         or (record.get("pinned") or {}).get("constraints") or [])]

    structured: dict[str, Any] = {"goal": "", "decisions": [], "constraints": [],
                                  "open_items": [], "files": [], "digest": "", "ok": True}
    summary_id = 0
    if summarise and old_turns:
        if background_summary:
            structured = heuristic_summary(old_turns)
        else:
            structured = summarise_turns(old_turns, summariser)

    decisions = _dedup(base_decisions + list(structured.get("decisions") or []))
    constraints = _dedup(base_constraints + list(structured.get("constraints") or []))
    open_items = [str(x) for x in (structured.get("open_items") or [])]
    files = [str(x) for x in (structured.get("files") or [])]

    # M1: the working notebook's pinned entries and open items go into the
    # hand-over verbatim, so the next segment starts with the task intact
    # (tiers doc §3.2, §4.1 "at boundaries"). This is what makes W2 hold.
    goal = str(structured.get("goal") or "")
    try:
        from freeda_core import working as _working

        contrib = _working.handover_contributions(principal, session)
    except Exception:  # noqa: BLE001 - the hand-over must still be built
        contrib = {}
    if contrib:
        # The owner's stated Goal outranks the summariser's derived goal.
        goal = str(contrib.get("goal") or "") or goal
        decisions = _dedup(decisions + list(contrib.get("decisions") or []))
        constraints = _dedup(constraints + list(contrib.get("constraints") or []))
        open_items = _dedup(open_items + list(contrib.get("open_items") or []))

    # 1) Write the new segment first (atomic), so a crash cannot lose the old one.
    path = segment.segment_path(principal, session, new_index)
    segment.write_segment(path, session=session, index=new_index, turns=tail,
                          created=now, seq_base=(tail[0]["seq"] if tail else seq_base),
                          extra={"summary": compose_body(structured) if summarise else ""})

    # 2) Archive summary for the compacted range (provenance to its turns).
    if summarise and old_turns:
        summary_id = archive.add_summary(
            principal, session=session, segment=old_name,
            turn_from=int(old_turns[0]["seq"]), turn_to=int(old_turns[-1]["seq"]),
            body=compose_body(structured), structured_json=json.dumps(structured, ensure_ascii=False),
            turn_ids=turn_ids)

    # 3) Build the hand-over and swap the pointer atomically.
    tail_seq_from = int(tail[0]["seq"]) if tail else seq_base
    tail_seq_to = int(tail[-1]["seq"]) if tail else seq_base
    pointers = recall_pointers(session, record) + [f"{session}#{_segment_stem(new_name)}#{tail_seq_from}-{tail_seq_to}"]
    handover = build_handover(
        segment_name=old_name, goal=goal,
        decisions=decisions, constraints=constraints, open_items=open_items,
        files=files, tail=tail, pointers=pointers, provider=provider, model=model)

    if new_name not in segments:
        segments.append(new_name)
    compactions = list(record.get("compactions") or [])
    compactions.append({"from": _segment_stem(old_name), "to": _segment_stem(new_name),
                        "ts": now, "summary_id": summary_id})
    _patch(session, segments=segments, active_segment=new_name,
           compactions=compactions, compact_due=False, tail_turns=len(tail),
           pinned={"decisions": decisions, "constraints": constraints},
           summary=f"{session}#{_segment_stem(new_name)}#{tail_seq_from}-{tail_seq_to}",
           handover={"segment": new_name, "text": handover, "pending": True,
                     "built": now})

    result = {
        "session": session, "from_segment": _segment_stem(old_name),
        "to_segment": _segment_stem(new_name), "summarised": bool(summarise and old_turns),
        "summary_id": summary_id, "turns": len(tail), "summarised_turns": len(old_turns),
        "handover_chars": len(handover), "ok": bool(structured.get("ok", True)),
    }

    # 4) Retry a slow/failed model summary in the background, never inline.
    if summarise and old_turns and background_summary and summariser is not None:
        _background_summary(session, principal, old_name, old_turns, new_name,
                            base_decisions, base_constraints, provider, model,
                            turn_ids, summariser)

    # The retained tail, so a caller can continue the live turn list from it.
    result["tail"] = tail
    return result


def _dedup(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _background_summary(session: str, principal: str, old_name: str,
                        old_turns: list[dict[str, Any]], new_name: str,
                        base_decisions: list[str], base_constraints: list[str],
                        provider: str, model: str,
                        turn_ids: Optional[Sequence[int]],
                        summariser: Optional[Callable[[str], str]] = None) -> None:
    def work() -> None:
        structured = summarise_turns(old_turns, summariser or _default_summariser(provider, model))
        if not structured.get("ok"):
            return
        # Only update if this is still the active segment (no later rotation).
        record = _record(session)
        if str(record.get("active_segment") or "") != new_name:
            return
        summary_id = archive.add_summary(
            principal, session=session, segment=old_name,
            turn_from=int(old_turns[0]["seq"]), turn_to=int(old_turns[-1]["seq"]),
            body=compose_body(structured), structured_json=json.dumps(structured, ensure_ascii=False),
            turn_ids=turn_ids)
        decisions = _dedup(base_decisions + list(structured.get("decisions") or []))
        constraints = _dedup(base_constraints + list(structured.get("constraints") or []))
        pointers = recall_pointers(session, record)
        handover = build_handover(
            segment_name=old_name, goal=str(structured.get("goal") or ""),
            decisions=decisions, constraints=constraints,
            open_items=structured.get("open_items") or [],
            files=structured.get("files") or [], tail=[], pointers=pointers,
            provider=provider, model=model)
        compactions = list(record.get("compactions") or [])
        if compactions:
            compactions[-1] = dict(compactions[-1], summary_id=summary_id)
        _patch(session, pinned={"decisions": decisions, "constraints": constraints},
               compactions=compactions,
               handover={"segment": new_name, "text": handover, "pending": True,
                         "built": int(time.time())})

    threading.Thread(target=work, name="freeda-compaction-summary", daemon=True).start()


def _default_summariser(provider: str, model: str) -> Optional[Callable[[str], str]]:
    """Route summary work to the ``utility`` role, a pinned model, or the active one.

    Priority: the ``utility`` role's resolved model (the model registry's whole
    point), then ``FREEDA_COMPACT_MODEL``, then the active provider's model.
    Returns ``None`` when no client is reachable, so the deterministic digest is
    kept.
    """
    forced = compact_model()
    if not forced:
        try:
            from . import models

            routed = models.utility_summariser()
        except Exception:  # noqa: BLE001 - routing is best-effort
            routed = None
        if routed is not None:
            return routed
    try:
        from freeda_app.runtime import assistant

        client = getattr(getattr(assistant, "Z", None), "c", None)
    except Exception:  # noqa: BLE001
        return None
    if client is None or not hasattr(client, "summarize_segment"):
        return None
    prompt_model = forced or model

    def summariser(text: str) -> str:
        return client.summarize_segment(text, model=prompt_model)

    return summariser


def summarise_session(session: str, *, turns: Sequence[Mapping[str, Any]],
                      **kwargs: Any) -> dict[str, Any]:
    """Convenience wrapper used by the ``compact_now`` tool."""
    return compact_now(session, turns=turns, **kwargs)


def _reset_provider_for(path: Path) -> str:
    """The provider key ``reset_session`` expects for a transcript path."""
    name = Path(path).name
    if name == "freeda.jsonl":
        return "lmstudio"
    if name.startswith("freeda-") and name.endswith(".jsonl"):
        return name[len("freeda-"):-len(".jsonl")]
    return ""


def compact_chat_if_due(client: Any, *, provider: str = "", model: str = "") -> str:
    """At a chat turn boundary: compact when due, reset PyClaw, return the hand-over.

    Called before a persistent chat turn. When the previous turn pushed usage
    past ``FREEDA_COMPACT_THRESHOLD`` (``note_context`` set ``compact_due``) this
    reads the transcript, rotates the segment, records the summary and starts a
    fresh PyClaw session, so the model's next context is bounded. Never raises:
    any failure returns no hand-over rather than delaying the turn.
    """
    try:
        raw = client.active_session_path()
    except Exception:  # noqa: BLE001
        return ""
    if not raw:
        return ""
    try:
        from freeda_app.runtime import freeda_sessions

        path = Path(raw)
        info = freeda_sessions.describe(path)
        session = str(info.get("id") or "")
        if not session:
            return ""
        if not is_due(session):
            return handover_for_session(session, consume=True)
        turns = freeda_sessions.transcript_turns(path)
        if turns:
            reset_provider = _reset_provider_for(path)
            compact_now(session, turns=turns, old_segment=path.name,
                        provider=provider or reset_provider,
                        model=model, background_summary=True)
            if reset_provider:
                try:
                    client.reset_session(reset_provider)
                except Exception:  # noqa: BLE001 - a failed reset is not fatal
                    pass
        return handover_for_session(session, consume=True)
    except Exception as exc:  # noqa: BLE001 - a boundary must never break a turn
        print(f"[freeda] compaction boundary skipped: {type(exc).__name__}: {exc}",
              flush=True)
        return ""



# --------------------------------------------------------------------------- OpenCode capture

def capture_opencode_compaction(conv: str, summary: str, *,
                                principal: str = "", turn_from: int = 0,
                                turn_to: int = 0) -> int:
    """Record OpenCode's own compaction summary as the segment summary (§12.4).

    In code mode OpenCode compacts itself, so we do not compact again; we keep
    its summary so recall and the hand-over have a real segment summary.
    """
    text = str(summary or "").strip()
    if not conv or not text:
        return 0
    record = _record(conv)
    principal = str(principal or record.get("principal") or session_model.OWNER)
    active = str(record.get("active_segment") or segment.segment_filename(conv, 1))
    summary_id = archive.add_summary(
        principal, session=conv, segment=active,
        turn_from=int(turn_from), turn_to=int(turn_to), body=text,
        structured_json=json.dumps({"source": "opencode_compaction", "ok": True}))
    compactions = list(record.get("compactions") or [])
    compactions.append({"from": segment.index_of(active) - 1 or 0, "to": segment.index_of(active),
                        "ts": int(time.time()), "summary_id": summary_id,
                        "source": "opencode"})
    _patch(conv, compactions=compactions, summary=text[:200])
    return summary_id
