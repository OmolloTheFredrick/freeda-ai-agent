"""The per-principal unified session store (W5 / S1, first slice).

One ``sessions`` table per principal at ``<home>/principals/<pid>/sessions.db``
holds every logical session — chat, project and internal — so the two JSON
indexes (``sessions.json``, ``code_sessions.json``) and the principal sidecar
(``session_principals.json``) can become one source of truth.

This is the first slice of W5 task 1: the table, its accessors and the
``FREEDA_SESSIONS_V2`` flag. Nothing reads it yet, so with the flag off (the
default) behaviour is exactly as before. Later slices add the read-through
compatibility layer over the JSON files, dual-write, and the reader switch.

The record holds the Phase 3 fields (Spec §10.1: kind, visibility, principal,
parent, project, segments, active_segment, summary, compactions, pinned,
handover) plus the W5 additions (``state``, ``last_turn``, ``thread``,
``entities``). The full record is stored as JSON so nothing is lost; the
indexed columns are derived from it on write and exist for queries.

Standard library only.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional

from . import paths, session_model

WRITE_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  principal TEXT NOT NULL DEFAULT 'owner',
  kind TEXT NOT NULL DEFAULT 'chat',
  visibility TEXT NOT NULL DEFAULT 'workspace',
  parent TEXT,
  project TEXT,
  updated INTEGER,
  record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_principal ON sessions(principal);
CREATE INDEX IF NOT EXISTS sessions_kind ON sessions(kind);
CREATE INDEX IF NOT EXISTS sessions_project ON sessions(project);
"""

#: W5 additions on top of Spec §10.1, kept in the record JSON.
EXTRA_FIELDS = ("state", "last_turn", "thread", "entities")


def enabled() -> bool:
    """The store is used only when ``FREEDA_SESSIONS_V2`` is on (default off)."""
    raw = os.environ.get("FREEDA_SESSIONS_V2", "0")
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def store_path(principal: str = session_model.OWNER) -> Path:
    return paths.principal_root(str(principal or session_model.OWNER)) / "sessions.db"


@contextmanager
def _connect(principal: str) -> Iterator[sqlite3.Connection]:
    path = store_path(principal)
    paths.ensure_private_dir(path.parent)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database was first created (idempotent).

    None are needed beyond the initial schema yet; the hook exists so a later
    slice can extend the table without a separate migration path, mirroring
    :func:`freeda_core.archive._migrate`.
    """
    _ = {str(row[1]) for row in conn.execute("PRAGMA table_info(sessions)")}


def normalize(record: Mapping[str, Any] | None, *, sid: str = "") -> dict[str, Any]:
    """Fill a record to the unified shape (Phase 3 defaults + W5 extras)."""
    rec = dict(record or {})
    if sid and not rec.get("id"):
        rec["id"] = sid
    out: dict[str, Any] = {**session_model.defaults(), **rec}
    # A record with a project but no explicit kind is a project session,
    # mirroring session_model.ensure_entry.
    if not (record or {}).get("kind") and out.get("project"):
        out["kind"] = session_model.KIND_PROJECT
    out["kind"] = session_model.kind_of(out)
    # Visibility follows the kind unless the caller set it explicitly, so an
    # internal record is hidden even though defaults() starts at workspace.
    out["visibility"] = (
        str((record or {}).get("visibility") or "").strip()
        or (session_model.VISIBILITY_HIDDEN
            if out["kind"] == session_model.KIND_INTERNAL
            else session_model.VISIBILITY_WORKSPACE))
    out["principal"] = session_model.principal_of(out)
    for field in EXTRA_FIELDS:
        out.setdefault(field, [] if field == "entities" else None)
    return out


def _row_to_record(row: sqlite3.Row) -> dict[str, Any]:
    try:
        rec = json.loads(row["record"])
    except (ValueError, TypeError):
        rec = {}
    if not isinstance(rec, dict):
        rec = {}
    rec.setdefault("id", row["id"])
    return rec


def _updated_of(rec: Mapping[str, Any]) -> int:
    try:
        return int(rec.get("updated"))
    except (TypeError, ValueError):
        return int(time.time())


def put(principal: str, record: Mapping[str, Any]) -> dict[str, Any]:
    """Upsert one session record; returns the normalized record stored."""
    rec = normalize(record, sid=str((record or {}).get("id") or ""))
    sid = str(rec.get("id") or "")
    if not sid:
        raise ValueError("session record needs an id")
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute(
            "INSERT INTO sessions(id, principal, kind, visibility, parent, "
            "project, updated, record) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET principal=excluded.principal, "
            "kind=excluded.kind, visibility=excluded.visibility, "
            "parent=excluded.parent, project=excluded.project, "
            "updated=excluded.updated, record=excluded.record",
            (sid, rec["principal"], rec["kind"], rec["visibility"],
             rec.get("parent"), rec.get("project"), _updated_of(rec),
             json.dumps(rec, ensure_ascii=False)),
        )
    return rec


def put_many(principal: str, records: Iterable[Mapping[str, Any]]) -> int:
    """Upsert many records; returns how many were written."""
    written = 0
    for rec in records:
        put(principal, rec)
        written += 1
    return written


def get(principal: str, sid: str) -> Optional[dict[str, Any]]:
    with _connect(principal) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id=?",
                           (str(sid or ""),)).fetchone()
    return _row_to_record(row) if row else None


def all(principal: str = session_model.OWNER) -> list[dict[str, Any]]:
    """Every record owned by ``principal``, newest first."""
    pid = str(principal or session_model.OWNER)
    with _connect(principal) as conn:
        rows = conn.execute(
            "SELECT * FROM sessions WHERE principal=? ORDER BY updated DESC, id",
            (pid,)).fetchall()
    return [_row_to_record(row) for row in rows]


def count(principal: str = session_model.OWNER) -> int:
    pid = str(principal or session_model.OWNER)
    with _connect(principal) as conn:
        return int(conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE principal=?", (pid,)).fetchone()[0])


def delete(principal: str, sid: str) -> bool:
    with WRITE_LOCK, _connect(principal) as conn:
        cur = conn.execute("DELETE FROM sessions WHERE id=?", (str(sid or ""),))
    return cur.rowcount > 0
