"""Read side of the turn archive: FTS search, turn lookup and range reads.

Extracted from ``archive`` — the query helpers and every read path over the
turn tables. Store infrastructure (``_connect`` etc.) is reached back in
``archive``; the facade re-exports these names lazily (PEP 562) so neither
import order can circularly break.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Optional, Sequence

import re
from pathlib import Path

from freeda_core import inject, session_model
from freeda_core.archive import _STOP, _connect, archive_path

# --------------------------------------------------------------------------- query helpers

def _fts_query(text: str, *, limit: int = 12) -> str:
    """Sanitise free text into an FTS5 ``MATCH`` expression.

    Punctuation and stop words are dropped so a pasted question never raises an
    FTS syntax error; the remaining terms are OR-ed for recall.
    """
    tokens = [t for t in re.findall(r"[A-Za-z0-9_]+", str(text or "").lower())
              if len(t) >= 2 and t not in _STOP]
    seen: list[str] = []
    for token in tokens:
        if token not in seen:
            seen.append(token)
    return " OR ".join(f'"{t}"' for t in seen[:limit])


def _allowed_scopes(principal: str) -> Optional[tuple[str, ...]]:
    """Scopes ``principal`` may read, or ``None`` for the owner fallback.

    A config that is present but invalid denies everything rather than
    silently widening scope (the loader refuses to start on a bad file).
    """
    try:
        from . import access

        cfg = access.load_config()
        if cfg is None:
            return None
        role = cfg.roles.get(access.effective().role)
        return role.memory_scopes if role else ()
    except Exception:  # noqa: BLE001 - an invalid config must not leak data
        return ()


def _scope_clause(principal: str) -> tuple[str, list[Any]]:
    scopes = _allowed_scopes(principal)
    if scopes is None:
        return "", []
    if not scopes:
        return "AND 0", []
    placeholders = ",".join("?" for _ in scopes)
    return f"AND t.scope IN ({placeholders})", list(scopes)


def count_turns(principal: str, session: str = "") -> int:
    if not archive_path(principal).exists():
        return 0
    try:
        with _connect(principal) as conn:
            if session:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM turns WHERE session=? AND deleted_at IS NULL",
                    (session,)).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM turns WHERE deleted_at IS NULL").fetchone()
            return int(row["n"] if row else 0)
    except sqlite3.Error:
        return 0


def tool_calls(principal: str = session_model.OWNER
               ) -> dict[str, list[dict[str, Any]]]:
    """Ordered tool invocations per session.

    Returns ``{session: [{name, segment, seq, ts}, ...]}`` in ``seq`` order.
    Only rows recorded as tool calls (``source='tool:<name>'``) are included,
    so a repeated procedure can be recovered from the archive without a model
    call (M6 candidate detection).
    """
    if not archive_path(principal).exists():
        return {}
    try:
        with _connect(principal) as conn:
            rows = conn.execute(
                "SELECT session, segment, seq, source, ts FROM turns "
                "WHERE source LIKE 'tool:%' AND deleted_at IS NULL "
                "ORDER BY session, seq").fetchall()
    except sqlite3.Error:
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        name = str(row["source"] or "")[len("tool:"):]
        if not name:
            continue
        out.setdefault(str(row["session"] or ""), []).append({
            "name": name,
            "segment": str(row["segment"] or ""),
            "seq": int(row["seq"] or 0),
            "ts": int(row["ts"] or 0),
        })
    return out


def get_turn(principal: str, turn_id: int) -> Optional[dict[str, Any]]:
    """One archived turn by id, with its pointer and text (for inspection)."""
    if not archive_path(principal).exists():
        return None
    try:
        with _connect(principal) as conn:
            row = conn.execute(
                "SELECT id, session, segment, seq, role, source, ts, scope, "
                "tainted, content FROM turns WHERE id=? AND deleted_at IS NULL",
                (int(turn_id),)).fetchone()
    except (sqlite3.Error, TypeError, ValueError):
        return None
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "session": str(row["session"] or ""),
        "segment": str(row["segment"] or ""),
        "seq": int(row["seq"] or 0),
        "role": str(row["role"] or ""),
        "source": str(row["source"] or ""),
        "ts": int(row["ts"] or 0),
        "scope": str(row["scope"] or "owner"),
        "tainted": bool(row["tainted"]),
        "text": str(row["content"] or ""),
        "pointer": (f"{row['session']}#{row['segment']}"
                    f"#{row['seq']}-{row['seq']}"),
    }


def search(principal: str, query: str, *, scope: str = "all",
           session: str = "", project: str = "", k: int = 8,
           include_hidden: bool = True) -> list[dict[str, Any]]:
    """FTS5 over the principal's turns. Returns newest-ranked snippets."""
    match = _fts_query(query)
    if not match or not archive_path(principal).exists():
        return []
    scope_sql, params = _scope_clause(principal)
    where = ["turns_fts MATCH ?", "t.deleted_at IS NULL"]
    values: list[Any] = [match]
    if scope == "session" and session:
        where.append("t.session = ?")
        values.append(session)
    if scope_sql:
        where.append(scope_sql.replace("AND ", "", 1))
        values.extend(params)
    sql = (
        "SELECT t.id, t.session, t.segment, t.seq, t.role, t.source, t.ts, "
        "t.scope, t.tainted, "
        "snippet(turns_fts, 0, '\u2039', '\u203a', ' \u2026 ', 12) AS snip, "
        "bm25(turns_fts) AS score "
        "FROM turns_fts JOIN turns t ON t.id = turns_fts.rowid "
        f"WHERE {' AND '.join(where)} ORDER BY score LIMIT ?"
    )
    values.append(max(1, int(k)))
    try:
        with _connect(principal) as conn:
            rows = conn.execute(sql, values).fetchall()
    except sqlite3.Error as exc:
        print(f"[freeda] archive search failed: {type(exc).__name__}: {exc}",
              flush=True)
        return []
    return [_result(principal, row) for row in rows]


def _hidden(principal: str, session: str) -> bool:
    try:
        from freeda_app.runtime import freeda_sessions
        info = freeda_sessions.record(session)
        if info:
            return session_model.is_hidden(info)
    except Exception:  # noqa: BLE001
        pass
    return False


def _result(principal: str, row: sqlite3.Row) -> dict[str, Any]:
    segment = str(row["segment"] or "")
    role = str(row["role"] or "")
    text = str(row["snip"] or "")
    if role == "user":
        # Old rows kept the injected retrieval/working block; show only the
        # owner's words when this snippet is expanded.
        text = inject.strip(text)
    return {
        "id": int(row["id"]),
        "session": str(row["session"] or ""),
        "segment": segment,
        "seq": int(row["seq"] or 0),
        "seq_from": int(row["seq"] or 0),
        "seq_to": int(row["seq"] or 0),
        "role": role,
        "source": str(row["source"] or ""),
        "ts": int(row["ts"] or 0),
        "scope": str(row["scope"] or "owner"),
        "tainted": bool(row["tainted"]),
        "text": text,
        "score": float(row["score"] or 0.0),
        "hidden": _hidden(principal, str(row["session"] or "")),
        "segment_stem": Path(segment).stem,
    }


def read_range(principal: str, session: str, *, segment: str = "",
               seq_from: Optional[int] = None, seq_to: Optional[int] = None,
               limit: int = 200) -> list[dict[str, Any]]:
    """Raw turns of one session between ``seq_from`` and ``seq_to`` (inclusive)."""
    if not session or not archive_path(principal).exists():
        return []
    where = ["session = ?", "deleted_at IS NULL"]
    values: list[Any] = [session]
    if segment:
        where.append("segment = ?")
        values.append(segment)
    if seq_from is not None:
        where.append("seq >= ?")
        values.append(int(seq_from))
    if seq_to is not None:
        where.append("seq <= ?")
        values.append(int(seq_to))
    sql = ("SELECT id, session, segment, seq, role, source, ts, scope, tainted, "
           "content, redacted FROM turns WHERE " + " AND ".join(where)
           + " ORDER BY seq LIMIT ?")
    values.append(max(1, int(limit)))
    with _connect(principal) as conn:
        rows = conn.execute(sql, values).fetchall()
    return [_turn_dict(r) for r in rows]


def turns_between(principal: str, *, start: float, end: float, limit: int = 500,
                  role: str = "") -> list[dict[str, Any]]:
    """Raw turns whose timestamp falls in ``[start, end)``, oldest first.

    Used by daily reflection, which asks "everything said today" rather than
    "the best match for a query".
    """
    if not archive_path(principal).exists():
        return []
    where = ["deleted_at IS NULL", "ts >= ?", "ts < ?"]
    values: list[Any] = [int(start), int(end)]
    if role:
        where.append("role = ?")
        values.append(str(role))
    sql = ("SELECT id, session, segment, seq, role, source, ts, scope, tainted, "
           "content, redacted FROM turns WHERE " + " AND ".join(where)
           + " ORDER BY ts, seq LIMIT ?")
    values.append(max(1, int(limit)))
    try:
        with _connect(principal) as conn:
            rows = conn.execute(sql, values).fetchall()
    except sqlite3.Error:
        return []
    return [_turn_dict(r) for r in rows]


def _turn_dict(r: sqlite3.Row) -> dict[str, Any]:
    """One archived turn as a plain dict, with an owner turn's block stripped."""
    role = str(r["role"] or "")
    content = str(r["content"] or "")
    return {
        "id": int(r["id"]), "session": str(r["session"]), "segment": str(r["segment"]),
        "seq": int(r["seq"]), "role": role, "source": str(r["source"]),
        "ts": int(r["ts"] or 0), "scope": str(r["scope"]), "tainted": bool(r["tainted"]),
        "content": inject.strip(content) if role == "user" else content,
        "redacted": bool(r["redacted"]),
    }

