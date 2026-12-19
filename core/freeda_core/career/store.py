"""The SQLite job store: dedupe, state and the briefing's reader.

One table, ``jobs``, under ``career/jobs.db``. A job's id is
``sha1(canonical_url)[:16]``; the canonical URL drops the query string except a
small allowlist of job-id parameters, so the same posting reached with tracking
parameters is one row. A second key — ``(lower(company), lower(title),
location)`` — catches the same role cross-posted on a different URL.

A dismissed job never comes back: an upsert that matches a dismissed row
updates ``last_seen`` only and reports ``dismissed``.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .. import paths
from . import ensure_root, root

STATES = ("new", "briefed", "shortlisted", "dismissed", "tailored", "applied", "failed")
#: Query parameters that identify a job and are kept when canonicalising.
ID_PARAMS = {"gh_jid", "jobid", "job_id", "currentjobid", "lever-origin", "job"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            TEXT PRIMARY KEY,
    canonical_url TEXT NOT NULL,
    title         TEXT NOT NULL DEFAULT '',
    company       TEXT NOT NULL DEFAULT '',
    location      TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT '',
    posted_at     TEXT NOT NULL DEFAULT '',
    description   TEXT NOT NULL DEFAULT '',
    first_seen    REAL NOT NULL,
    last_seen     REAL NOT NULL,
    text_hash     TEXT NOT NULL DEFAULT '',
    score         INTEGER,
    reasons       TEXT NOT NULL DEFAULT '[]',
    state         TEXT NOT NULL DEFAULT 'new',
    note          TEXT NOT NULL DEFAULT '',
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state);
CREATE INDEX IF NOT EXISTS jobs_second_key ON jobs(lower(company), lower(title), lower(location));
"""


def db_path() -> Path:
    return root() / "jobs.db"


def canonical_url(url: str) -> str:
    """A URL with tracking noise removed; job-id parameters are kept."""
    text = str(url or "").strip()
    if not text:
        return ""
    parts = urlsplit(text)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
            if k.lower() in ID_PARAMS]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path,
                       urlencode(kept), ""))


def job_id(url: str) -> str:
    """The stable id for a posting URL."""
    return hashlib.sha1(canonical_url(url).encode("utf-8")).hexdigest()[:16]


def _connect() -> sqlite3.Connection:
    ensure_root()
    path = db_path()
    fresh = not path.exists()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    # Migrate a pre-description store in place (SQLite ADD COLUMN is cheap).
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    if "description" not in columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        conn.commit()
    if fresh:
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return conn


def _text(value: Any, limit: int = 300) -> str:
    return " ".join(str(value or "").split())[:limit]


def _row(row: sqlite3.Row | None) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    job = dict(row)
    try:
        job["reasons"] = json.loads(job.get("reasons") or "[]")
    except (TypeError, ValueError):
        job["reasons"] = []
    return job


def upsert(posting: dict[str, Any], *, now: Optional[float] = None) -> dict[str, Any]:
    """Insert a posting, or update the row that already represents it.

    Returns ``{"id", "created", "dismissed"}``. ``created`` is False when the
    posting matched an existing row by either key.
    """
    url = str(posting.get("url") or "")
    canonical = canonical_url(url)
    if not canonical:
        raise ValueError("a posting needs a URL")
    jid = job_id(canonical)
    ts = float(now if now is not None else time.time())
    title = _text(posting.get("title"))
    company = _text(posting.get("company"))
    location = _text(posting.get("location"))
    source = _text(posting.get("source"), 80)
    posted_at = _text(posting.get("posted_at"), 40)
    description = _text(posting.get("description") or posting.get("snippet"), 20_000)
    text_hash = _text(posting.get("text_hash"), 64)
    conn = _connect()
    try:
        existing = conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
        if existing is None and (company or title or location):
            existing = conn.execute(
                "SELECT * FROM jobs WHERE lower(company) = lower(?) "
                "AND lower(title) = lower(?) AND lower(location) = lower(?)",
                (company, title, location)).fetchone()
        if existing is not None:
            conn.execute(
                "UPDATE jobs SET last_seen = ?, text_hash = COALESCE(NULLIF(?,''), text_hash), "
                "description = COALESCE(NULLIF(?,''), description), "
                "canonical_url = COALESCE(NULLIF(?,''), canonical_url), updated_at = ? WHERE id = ?",
                (ts, text_hash, description, canonical, ts, existing["id"]))
            conn.commit()
            return {"id": existing["id"], "created": False,
                    "dismissed": existing["state"] == "dismissed"}
        conn.execute(
            "INSERT INTO jobs (id, canonical_url, title, company, location, source, "
            "posted_at, description, first_seen, last_seen, text_hash, state, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,'new',?)",
            (jid, canonical, title, company, location, source, posted_at, description,
             ts, ts, text_hash, ts))
        conn.commit()
        return {"id": jid, "created": True, "dismissed": False}
    finally:
        conn.close()


def get(jid: str) -> Optional[dict[str, Any]]:
    conn = _connect()
    try:
        return _row(conn.execute("SELECT * FROM jobs WHERE id = ?", (str(jid),)).fetchone())
    finally:
        conn.close()


def list_jobs(*, state: str = "", min_score: Optional[int] = None,
              limit: int = 50, include_dismissed: bool = False) -> list[dict[str, Any]]:
    """Jobs, best score first, newest first on a tie."""
    where, args = [], []
    if state:
        if state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        where.append("state = ?")
        args.append(state)
    elif not include_dismissed:
        where.append("state != 'dismissed'")
    if min_score is not None:
        where.append("COALESCE(score, -1) >= ?")
        args.append(int(min_score))
    sql = "SELECT * FROM jobs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY COALESCE(score, -1) DESC, last_seen DESC LIMIT ?"
    args.append(max(1, min(500, int(limit))))
    conn = _connect()
    try:
        return [_row(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def set_score(jid: str, score: Optional[int], reasons: Iterable[Any] = (),
              *, now: Optional[float] = None) -> bool:
    ts = float(now if now is not None else time.time())
    conn = _connect()
    try:
        cur = conn.execute("UPDATE jobs SET score = ?, reasons = ?, updated_at = ? WHERE id = ?",
                           (None if score is None else int(score),
                            json.dumps(list(reasons)), ts, str(jid)))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def set_state(jid: str, state: str, *, note: str = "",
              now: Optional[float] = None) -> bool:
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    ts = float(now if now is not None else time.time())
    conn = _connect()
    try:
        cur = conn.execute("UPDATE jobs SET state = ?, note = ?, updated_at = ? WHERE id = ?",
                           (state, _text(note), ts, str(jid)))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def dismiss(jid: str, reason: str = "", *, now: Optional[float] = None) -> bool:
    return set_state(jid, "dismissed", note=reason, now=now)


def seen_ids() -> set[str]:
    """Every id the store already knows, whatever its state."""
    conn = _connect()
    try:
        return {row["id"] for row in conn.execute("SELECT id FROM jobs").fetchall()}
    finally:
        conn.close()


def count(*, state: str = "") -> int:
    conn = _connect()
    try:
        if state:
            return int(conn.execute("SELECT COUNT(*) FROM jobs WHERE state = ?",
                                    (state,)).fetchone()[0])
        return int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
    finally:
        conn.close()
