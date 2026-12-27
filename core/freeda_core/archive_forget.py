"""Forgetting: cascading deletes over the archive, with previews.

Extracted from ``archive`` — ``forget`` and its preview plus the legacy
aimemory variant. Store infrastructure is reached back in ``archive``; the
facade re-exports these names lazily (PEP 562).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

import os
import time

from freeda_core import audit
from freeda_core.archive import WRITE_LOCK, _connect, _note_snapshot_change, archive_path
from freeda_core.archive_read import _fts_query

# --------------------------------------------------------------------------- forgetting

def forget(principal: str, *, query: str = "", ids: Optional[Sequence[int]] = None,
           turns: bool = True, summaries: bool = True, confirm: bool = False,
           aimemory: bool = True, aimemory_path: Optional[Path] = None) -> dict[str, Any]:
    """Cascade-forget matching turns, summaries, facts and aimemory entries.

    Steps (spec §11.4): mark the source turns deleted and blank their content
    (the row is kept so sequence numbers and provenance stay valid); mark every
    derived summary stale via ``sources``; rebuild the FTS index; and write an
    audit record that names what was forgotten **by id and count, never by
    content**. ``confirm`` must be true to actually delete.
    """
    result: dict[str, Any] = {
        "turns": [], "summaries": [], "facts": [], "aimemory": 0,
        "confirmed": bool(confirm),
    }
    if not confirm:
        result["preview"] = _forget_preview(principal, query, ids)
        return result

    match = _fts_query(query) if query else ""
    with WRITE_LOCK, _connect(principal) as conn:
        selected: list[sqlite3.Row] = []
        if ids:
            placeholders = ",".join("?" for _ in ids)
            selected = conn.execute(
                f"SELECT id FROM turns WHERE id IN ({placeholders})", list(ids)
            ).fetchall()
        elif match:
            selected = conn.execute(
                "SELECT t.id FROM turns_fts JOIN turns t ON t.id = turns_fts.rowid "
                "WHERE turns_fts MATCH ? AND t.deleted_at IS NULL",
                (match,)).fetchall()
        turn_ids = [int(r["id"]) for r in selected]
        stamp = int(time.time())
        for turn_id in turn_ids:
            conn.execute(
                "UPDATE turns SET content='', deleted_at=?, redacted=1 WHERE id=?",
                (stamp, turn_id))

        stale: list[int] = []
        stale_facts: list[str] = []
        if turn_ids and summaries:
            placeholders = ",".join("?" for _ in turn_ids)
            rows = conn.execute(
                f"SELECT DISTINCT derived_id FROM sources WHERE derived_kind='summary' "
                f"AND turn_id IN ({placeholders})", turn_ids).fetchall()
            stale = [int(r["derived_id"]) for r in rows]
            if stale:
                splace = ",".join("?" for _ in stale)
                conn.execute(
                    f"UPDATE summaries SET stale=1 WHERE id IN ({splace})", stale)
        if turn_ids:
            # A fact whose source turn is forgotten turns stale, never active:
            # it stays reachable by id but drops out of every retrieval (§13.4).
            placeholders = ",".join("?" for _ in turn_ids)
            rows = conn.execute(
                f"SELECT DISTINCT derived_id FROM sources WHERE derived_kind='fact' "
                f"AND turn_id IN ({placeholders})", turn_ids).fetchall()
            stale_facts = [str(r["derived_id"]) for r in rows
                           if r["derived_id"] is not None]
            if stale_facts:
                fplace = ",".join("?" for _ in stale_facts)
                conn.execute(
                    f"UPDATE facts SET status='stale', updated=? WHERE id IN ({fplace})",
                    [stamp] + stale_facts)
        conn.execute("INSERT INTO turns_fts(turns_fts) VALUES('rebuild')")

    aimemory_deleted = 0
    if aimemory:
        aimemory_deleted = forget_aimemory(query, ids=None, db_path=aimemory_path)

    result["turns"] = turn_ids
    result["summaries"] = stale
    result["facts"] = stale_facts
    result["aimemory"] = aimemory_deleted
    # A forget is broad: wipe the principal's whole snapshot cache.
    _note_snapshot_change(principal, all_=True)
    audit.record("forget", principal=principal, gate="owner",
                 turns=len(turn_ids), summaries=len(stale), facts=len(stale_facts),
                 aimemory=aimemory_deleted, turn_ids=turn_ids[:50],
                 summary_ids=stale[:50], fact_ids=stale_facts[:50],
                 query_hash=audit.arg_hash(query) if query else "")
    return result


def _forget_preview(principal: str, query: str, ids: Optional[Sequence[int]]) -> dict[str, int]:
    if not archive_path(principal).exists():
        return {"turns": 0, "summaries": 0}
    match = _fts_query(query) if query else ""
    with _connect(principal) as conn:
        if ids:
            placeholders = ",".join("?" for _ in ids)
            n = conn.execute(
                f"SELECT COUNT(*) AS n FROM turns WHERE id IN ({placeholders})",
                list(ids)).fetchone()["n"]
        elif match:
            n = conn.execute(
                "SELECT COUNT(*) AS n FROM turns_fts JOIN turns t ON t.id = turns_fts.rowid "
                "WHERE turns_fts MATCH ? AND t.deleted_at IS NULL", (match,)
            ).fetchone()["n"]
        else:
            n = 0
    return {"turns": int(n), "summaries": 0}


def forget_aimemory(query: str, *, ids: Optional[Sequence[int]] = None,
                    db_path: Optional[Path] = None) -> int:
    """Delete matching rows from the curated aimemory database.

    The database lives at ``recall/aimemory.db`` (``FREEDA_AIMEMORY_DB``
    overrides it). Only ``memories`` rows are touched; the FTS triggers keep
    the index consistent. Returns the number of rows deleted.
    """
    path = Path(db_path) if db_path else _aimemory_path()
    if not path.exists():
        return 0
    try:
        conn = sqlite3.connect(str(path), timeout=10.0)
    except sqlite3.Error:
        return 0
    try:
        if ids:
            placeholders = ",".join("?" for _ in ids)
            cur = conn.execute(
                f"DELETE FROM memories WHERE id IN ({placeholders})", list(ids))
        elif query:
            like = f"%{query.strip()}%"
            cur = conn.execute(
                "DELETE FROM memories WHERE content LIKE ? OR tags LIKE ?",
                (like, like))
        else:
            return 0
        conn.commit()
        return int(cur.rowcount or 0)
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def _aimemory_path() -> Path:
    raw = os.environ.get("FREEDA_AIMEMORY_DB")
    if raw:
        return Path(raw).expanduser()
    return Path(__file__).resolve().parent.parent / "recall" / "aimemory.db"

