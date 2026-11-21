"""Recall over the archive, and §20 pre-turn retrieval (Phase 4).

:mod:`freeda_core.archive` stores the turns; this module answers:

  * :func:`session_search` — FTS5 over the principal's turns, with a scope
  * :func:`session_recall` — summaries first, then drill into raw turns
  * :func:`session_read`   — a raw turn range by pointer
  * :func:`session_list`   — sessions the principal may see (hidden included)
  * :func:`retrieve_for_turn` — §20.2 automatic retrieval: a cheap keyword
    query whose snippets are appended to the user input, never the prompt

Recall is keyed by *logical session* and principal, never by segment, so a
turn in segment 3 searches segments 1 and 2 identically. ``scope='auto'``
widens from session to project to all only when the best match is weak, and
every result states its level and whether its session is hidden.

Standard library only.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Optional

from . import archive, session_model

#: ``session_recall(scope='auto')`` widens when the best bm25 score is weaker
#: (numerically greater) than this floor. Configurable; tuned by eval_recall.py.
AUTO_SCORE_FLOOR = float(os.environ.get("FREEDA_RECALL_SCORE_FLOOR", "-0.25"))

#: §20.2 budget: snippets, window share and wall-clock ceiling.
MAX_SNIPPETS = int(os.environ.get("FREEDA_RECALL_SNIPPETS", "5"))
BUDGET_RATIO = 0.08
BUDGET_MS = 200

_GREETING_RE = re.compile(
    r"^(?:hi|hey|hello|yo|sup|greetings|good\s+(?:morning|afternoon|evening)|"
    r"thanks|thank you|ok|okay|yes|no|sure|cool|nice)\b",
    re.IGNORECASE,
)
_DEFAULT_WINDOW = 4096


def _pointer(row: dict[str, Any]) -> str:
    stem = row.get("segment_stem") or row.get("segment") or ""
    return f"{row.get('session', '')}#{stem}#{row.get('seq_from')}-{row.get('seq_to')}"


def _label(row: dict[str, Any], now: Optional[float] = None) -> str:
    if str(row.get("session", "")).startswith("c-"):
        return "project"
    ts = int(row.get("ts") or 0)
    if ts:
        return time.strftime("%Y-%m-%d", time.localtime(ts))
    return "session"


# --------------------------------------------------------------------------- search

def session_search(principal: str, query: str, *, scope: str = "all",
                   k: int = 8, session: str = "", project: str = "",
                   include_hidden: bool = True) -> list[dict[str, Any]]:
    """FTS5 over turns, filtered by the principal and the requested scope."""
    if scope == "project" and project:
        allowed = _project_sessions(project)
        rows = archive.search(principal, query, scope="all", session=session,
                              k=k * 3, include_hidden=include_hidden)
        rows = [r for r in rows if r["session"] in allowed][:k]
    else:
        rows = archive.search(principal, query, scope=scope, session=session,
                              k=k, include_hidden=include_hidden)
    for row in rows:
        row["level"] = "turn"
        row["pointer"] = _pointer(row)
        row["hidden"] = bool(row.get("hidden"))
    return rows


def _project_sessions(project: str) -> set[str]:
    if not project:
        return set()
    try:
        import code_backend

        return set(code_backend.conversation_ids_in(project, include_hidden=True))
    except Exception:  # noqa: BLE001
        return set()


def _scoped_search(principal: str, query: str, scope: str, *, k: int,
                   session: str, project: str) -> list[dict[str, Any]]:
    if scope == "session" and session:
        return session_search(principal, query, scope="session", session=session, k=k)
    if scope == "project" and project:
        allowed = _project_sessions(project)
        rows = session_search(principal, query, scope="all", k=k * 3)
        return [r for r in rows if r["session"] in allowed][:k]
    return session_search(principal, query, scope="all", k=k)


# --------------------------------------------------------------------------- recall

def session_recall(principal: str, query: str, *, k: int = 5,
                   scope: str = "auto", depth: str = "summary",
                   session: str = "", project: str = "") -> dict[str, Any]:
    """Summaries first, then the raw turns that match.

    ``depth='summary'`` returns segment summaries with turn pointers;
    ``depth='turns'`` returns the raw turns for the matching range. Phase 4
    has no summaries yet, so a summary query falls back to turn snippets (which
    Phase 5 then upgrades without changing this interface).
    """
    out: dict[str, Any] = {"query": query, "scope": scope, "depth": depth,
                           "results": [], "widened": False}
    if not query.strip():
        return out

    if depth == "summary" and session:
        summaries = _matching_summaries(principal, session, query)
        if summaries:
            out["results"] = summaries
            return out

    order = _scope_order(scope, session, project)
    for index, level in enumerate(order):
        rows = _scoped_search(principal, query, level, k=k, session=session,
                              project=project)
        if not rows:
            continue
        best = min(float(r.get("score") or 0.0) for r in rows)
        out["results"] = [dict(r, level="turn") for r in rows]
        if index > 0:
            out["widened"] = True
        # Only widen when the seat-of-pants score is weak.
        if level == order[-1] or best <= AUTO_SCORE_FLOOR:
            break
    return out


def _scope_order(scope: str, session: str, project: str) -> list[str]:
    if scope == "auto":
        order = ["session", "project", "all"]
    elif scope in ("session", "project", "all"):
        order = [scope]
    else:
        order = ["all"]
    # Drop levels we cannot search (no session / no project).
    if not session:
        order = [s for s in order if s != "session"]
    if not project:
        order = [s for s in order if s != "project"]
    return order or ["all"]


def _matching_summaries(principal: str, session: str,
                        query: str) -> list[dict[str, Any]]:
    terms = [t for t in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(t) >= 3]
    if not terms:
        return []
    hits: list[dict[str, Any]] = []
    for summary in archive.summaries_for(principal, session):
        body = str(summary.get("body") or "").lower()
        if all(term in body for term in terms):
            hits.append({
                "level": "summary",
                "session": summary["session"],
                "segment": summary["segment"],
                "segment_stem": summary["segment"],
                "seq_from": int(summary["turn_from"]),
                "seq_to": int(summary["turn_to"]),
                "text": str(summary.get("body") or ""),
                "stale": bool(summary.get("stale")),
                "hidden": bool(_hidden(session)),
                "pointer": f"{summary['session']}#{summary['segment']}"
                           f"#{summary['turn_from']}-{summary['turn_to']}",
            })
    return hits


def _hidden(session: str) -> bool:
    try:
        import freeda_sessions

        info = freeda_sessions.record(session)
        return session_model.is_hidden(info) if info else False
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------- read / list

def session_read(principal: str, session: str, *, segment: str = "",
                 seq_from: Optional[int] = None, seq_to: Optional[int] = None,
                 limit: int = 200) -> list[dict[str, Any]]:
    """Raw turns by range; the lowest level of the drill-down chain."""
    return archive.read_range(principal, session, segment=segment,
                              seq_from=seq_from, seq_to=seq_to, limit=limit)


def session_list(principal: str, *, kind: str = "",
                 include_hidden: bool = True) -> list[dict[str, Any]]:
    """Sessions the principal owns, newest first, hidden ones included."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        import freeda_sessions

        for row in freeda_sessions.list_sessions(principal, include_hidden=include_hidden):
            sid = str(row.get("id") or "")
            if not sid or sid in seen:
                continue
            if str(row.get("principal") or session_model.OWNER) != str(principal):
                continue
            seen.add(sid)
            rows.append({
                "session": sid, "title": row.get("title") or "",
                "kind": row.get("kind") or "chat",
                "hidden": session_model.is_hidden(row),
                "updated": float(row.get("updated") or 0),
                "turns": int(row.get("turns") or 0),
                "source": "pyclaw",
            })
    except Exception:  # noqa: BLE001
        pass
    try:
        import code_backend

        for conv in code_backend.all_conversation_ids(include_hidden=include_hidden,
                                                      principal=principal):
            if conv in seen:
                continue
            seen.add(conv)
            entry = code_backend.record(conv) if hasattr(code_backend, "record") else {}
            rows.append({
                "session": conv, "title": conv, "kind": "project",
                "hidden": session_model.is_hidden(entry),
                "updated": float((entry or {}).get("updated") or 0),
                "turns": int((entry or {}).get("turns") or 0),
                "source": "code",
            })
    except Exception:  # noqa: BLE001
        pass
    if kind:
        rows = [r for r in rows if r["kind"] == kind]
    rows.sort(key=lambda r: r["updated"], reverse=True)
    return rows


# --------------------------------------------------------------------------- §20.2 retrieval

def is_trivial(text: str) -> bool:
    """True for greetings, one-word replies and empty input."""
    stripped = " ".join(str(text or "").split())
    if len(stripped) < 4:
        return True
    if _GREETING_RE.match(stripped):
        return True
    if len(stripped.split()) <= 1:
        return True
    return False


def retrieve_for_turn(user_text: str, principal: str = session_model.OWNER,
                      *, session: str = "", project: str = "",
                      open_items: str = "", provider: str = "",
                      model: str = "", max_snippets: int = MAX_SNIPPETS,
                      budget_ms: int = BUDGET_MS,
                      budget_ratio: float = BUDGET_RATIO) -> str:
    """Return the ``[Relevant memory]`` block for a turn, or ``""``.

    Cheap (FTS5, no model call), bounded (snippets, ~8% of the window, a
    wall-clock budget) and never blocking: any error or overrun returns no
    injection rather than delaying the turn.
    """
    if not archive.enabled() or is_trivial(user_text):
        return ""
    started = time.monotonic()
    try:
        _ensure_ingested(principal)
        query = " ".join(part for part in (user_text, open_items) if part)
        recall = session_recall(principal, query, k=max_snippets,
                                scope="auto", depth="summary",
                                session=session, project=project)
        rows = recall.get("results") or []
        if not rows:
            return ""
        window = _window(provider, model)
        budget_tokens = max(64, int(window * budget_ratio))
        lines: list[str] = []
        used_tokens = 0
        for row in rows[:max_snippets]:
            if (time.monotonic() - started) * 1000.0 > budget_ms:
                break
            text = " ".join(str(row.get("text") or "").split())
            if not text:
                continue
            line = f"- ({_pointer(row)}, {_label(row)}) {text}"
            used_tokens += max(1, len(line) // 4)
            if used_tokens > budget_tokens and lines:
                break
            lines.append(line)
        if not lines:
            return ""
        return "[Relevant memory]\n" + "\n".join(lines)
    except Exception as exc:  # noqa: BLE001 - retrieval is best effort
        print(f"[freeda] pre-turn retrieval skipped: {type(exc).__name__}: {exc}",
              flush=True)
        return ""


def _window(provider: str, model: str) -> int:
    if not provider:
        return _DEFAULT_WINDOW
    try:
        import context_utils

        return int(context_utils.get_context_window(provider, model))
    except Exception:  # noqa: BLE001
        return _DEFAULT_WINDOW


_backfill_lock = threading.Lock()
_backfill_running: set[str] = set()


def _ensure_ingested(principal: str) -> None:
    """Kick off a one-time background backfill when the archive is empty.

    Ingestion runs on a daemon thread, never inline: §20.2 says a turn must not
    be blocked by retrieval, and a first-run backfill of every transcript can
    take far longer than the budget. The turn that triggers it simply sees no
    snippets; later turns find the archive populated.
    """
    if archive.count_turns(principal) > 0:
        return
    with _backfill_lock:
        if principal in _backfill_running:
            return
        _backfill_running.add(principal)

    def worker() -> None:
        try:
            archive.ingest_all(principal)
        except Exception:  # noqa: BLE001 - best effort
            pass
        finally:
            with _backfill_lock:
                _backfill_running.discard(principal)

    threading.Thread(target=worker, name="freeda-archive-backfill",
                     daemon=True).start()
