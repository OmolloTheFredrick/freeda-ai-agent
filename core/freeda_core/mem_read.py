"""Read side of the long-term memory store: lookups, ranking and search.

Extracted from ``mem`` — item retrieval, FTS search, the kinds summary and the
inspect helper. Store infrastructure (``_connect``, scoping, the row mapping)
is imported back from ``mem``; that circular pair is safe because ``mem`` only
imports this module at its end.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Optional, Sequence

import time

from freeda_core import audit
from freeda_core.mem import (
    DEFAULT_STATUSES,
    _allowed_scopes,
    _connect,
    _decode,
    _match_expr,
    _row,
    _scope_clause,
    _store_exists,
)

# --------------------------------------------------------------------------- read

def get(principal: str, mem_id: str) -> Optional[dict[str, Any]]:
    if not _store_exists(principal):
        return None
    try:
        with _connect(principal) as conn:
            row = conn.execute("SELECT * FROM facts WHERE id=?", (mem_id,)).fetchone()
    except sqlite3.Error:
        return None
    return _row(principal, row) if row else None


def sources(principal: str, mem_id: str) -> list[dict[str, Any]]:
    if not _store_exists(principal):
        return []
    try:
        with _connect(principal) as conn:
            rows = conn.execute(
                "SELECT turn_id, note FROM sources "
                "WHERE derived_kind='fact' AND derived_id=? ORDER BY rowid",
                (mem_id,)).fetchall()
    except sqlite3.Error:
        return []
    return [{"turn_id": (int(r["turn_id"]) if r["turn_id"] is not None else None),
             "note": str(r["note"] or "")} for r in rows]


def events(principal: str, mem_id: str) -> list[dict[str, Any]]:
    if not _store_exists(principal):
        return []
    try:
        with _connect(principal) as conn:
            rows = conn.execute(
                "SELECT ts, event, detail FROM fact_events WHERE fact_id=? "
                "ORDER BY ts, rowid", (mem_id,)).fetchall()
    except sqlite3.Error:
        return []
    return [{"ts": int(r["ts"] or 0), "event": str(r["event"] or ""),
             "detail": str(r["detail"] or "")} for r in rows]


def _rank(row: sqlite3.Row) -> float:
    """One usefulness score: match (bm25) x recency x usefulness."""
    bm25 = float(row["score"] or 0.0)          # lower is better
    match = 1.0 / (1.0 + max(0.0, bm25 + 1.0))
    now = time.time()
    age_days = max(0.0, (now - float(row["created"] or now)) / 86_400.0)
    recency = 1.0 / (1.0 + age_days / 90.0)
    salience = float(row["salience"] or 0.0)
    used = min(int(row["use_count"] or 0), 5)
    shown = int(row["shown_count"] or 0)
    usefulness = 0.5 + salience + 0.1 * used - 0.02 * max(0, shown - int(row["use_count"] or 0))
    status_weight = 1.0 if str(row["status"]) == "active" else 0.6
    return round(match * recency * max(0.05, usefulness) * status_weight, 6)


def created_between(principal: str, *, start: float, end: float,
                    limit: int = 100) -> list[dict[str, Any]]:
    """Items created in ``[start, end)``, oldest first, without ranking.

    Daily reflection needs "what was learned today", not "what matches a
    query", so this is a plain time window (no FTS, no provenance rows).
    """
    if not _store_exists(principal):
        return []
    try:
        with _connect(principal) as conn:
            rows = conn.execute(
                "SELECT id, kind, text, scope, project, status, created, updated, "
                "superseded_by, tainted FROM facts "
                "WHERE created >= ? AND created < ? ORDER BY created LIMIT ?",
                (int(start), int(end), max(1, int(limit)))).fetchall()
    except sqlite3.Error:
        return []
    return [{
        "id": str(r["id"]), "kind": str(r["kind"] or "fact"),
        "text": _decode(str(r["text"] or "")), "scope": str(r["scope"] or "owner"),
        "project": str(r["project"] or ""), "status": str(r["status"] or ""),
        "created": int(r["created"] or 0), "updated": int(r["updated"] or 0),
        "superseded_by": str(r["superseded_by"] or ""),
        "tainted": bool(r["tainted"]),
    } for r in rows]


def search(principal: str, query: str, *, kinds: Optional[Sequence[str]] = None,
           statuses: Sequence[str] = DEFAULT_STATUSES, scope: str = "all",
           project: str = "", k: int = 8, include_tainted: bool = True,
           now: Optional[float] = None) -> list[dict[str, Any]]:
    """FTS5 over the principal's items, scope-filtered inside the query.

    ``statuses`` defaults to active + proposed; superseded/stale/rejected stay
    out unless asked for by id through :func:`get`. Results are ranked by one
    score (match x recency x usefulness) and each carries a ``match`` field.
    """
    text = str(query or "").strip()
    if text and text != "*":
        match = _match_expr(text)
        if match is None:
            return []
    else:
        match = ""
    if not _store_exists(principal):
        return []
    scope_sql, params = _scope_clause(principal)
    where: list[str] = []
    values: list[Any] = []
    if match:
        where.append("facts_fts MATCH ?")
        values.append(match)
    if statuses:
        placeholders = ",".join("?" for _ in statuses)
        where.append(f"m.status IN ({placeholders})")
        values.extend(statuses)
    if kinds:
        placeholders = ",".join("?" for _ in kinds)
        where.append(f"m.kind IN ({placeholders})")
        values.extend(kinds)
    if scope == "project" and project:
        where.append("m.project = ?")
        values.append(project)
    elif scope == "owner":
        where.append("m.scope = 'owner'")
    if scope_sql:
        where.append(scope_sql.replace("AND ", "", 1))
        values.extend(params)
    if not include_tainted:
        where.append("m.tainted = 0")
    clauses = " AND ".join(where) if where else "1=1"
    if match:
        sql = (
            "SELECT m.*, bm25(facts_fts) AS score "
            "FROM facts_fts JOIN facts m ON m.rowid = facts_fts.rowid "
            f"WHERE {clauses}"
        )
    else:
        sql = f"SELECT m.*, 0.0 AS score FROM facts m WHERE {clauses}"
    try:
        with _connect(principal) as conn:
            rows = conn.execute(sql, values).fetchall()
    except sqlite3.Error as exc:
        print(f"[freeda] memory search failed: {type(exc).__name__}: {exc}",
              flush=True)
        return []
    ranked = sorted(rows, key=_rank, reverse=True)[: max(1, int(k))]
    out = []
    for row in ranked:
        item = _row(principal, row, score=_rank(row))
        item["match"] = query
        item["why"] = _why(item, query)
        out.append(item)
    return out


def _why(item: dict[str, Any], query: str) -> str:
    """A short, human-readable reason this item matched (M7)."""
    bits = [item["kind"]]
    if item.get("status") and item["status"] != "active":
        bits.append(item["status"])
    if item.get("trigger"):
        bits.append(f"trigger {item['trigger']}")
    if item.get("use_count"):
        bits.append(f"used {item['use_count']}x")
    if item.get("tainted"):
        bits.append("tainted")
    if query and query != "*":
        bits.append(f"matched {query!r}")
    return ", ".join(bits)


def kinds_summary(principal: str, query: str = "", *, k: int = 20,
                  include_tainted: bool = True) -> dict[str, list[dict[str, Any]]]:
    """Active items grouped by kind, for "what do you know about X"."""
    items = search(principal, query or "*", k=k, include_tainted=include_tainted,
                   statuses=("active",))
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(item["kind"], []).append(item)
    return grouped


def visible(principal: str, scope: str) -> bool:
    """True when the current reader may see an item stored in ``scope``.

    ``search`` filters inside the FTS query, but ``inspect``/``get`` can be
    handed an explicit id, which would otherwise bypass that filter. Fail
    closed: an invalid config denies rather than widens.
    """
    scopes = _allowed_scopes(principal)
    if scopes is None:
        return True
    return str(scope or "owner") in scopes


def inspect(principal: str, mem_id: str) -> Optional[dict[str, Any]]:
    """One item with its sources, history and where it was used."""
    item = get(principal, mem_id)
    if item is None:
        return None
    if not visible(principal, item.get("scope", "owner")):
        # An explicit id must not reveal an item outside the reader's scopes.
        return None
    audit.record("inspect", principal=principal, id=mem_id)
    return {"item": item, "sources": item["sources"], "history": events(principal, mem_id)}

