"""The per-principal conversation archive (Phase 4 of the implementation plan).

Every turn of every transcript is copied, redacted, into one SQLite database
per principal at ``<home>/principals/<pid>/archive.db``. Because the database
is per principal, a guest query can never reach owner rows; within one root
``scope`` and ``tainted`` are applied inside the FTS query.

A single writer is the only path in: :func:`ingest_turn` redacts, inserts and
lets the FTS triggers update the index. Ingestion is idempotent on
``(session, segment, seq)`` and safe to run in the background. ``FREEDA_ARCHIVE=0``
disables it.

Raw transcripts are never edited. Forgetting keeps the row (sequence numbers
and provenance stay valid) but blanks the content and marks derived summaries
stale through the ``sources`` table.

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional, Sequence

from . import audit, inject, paths, redact, session_model

WRITE_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
  id INTEGER PRIMARY KEY, session TEXT, segment TEXT, seq INTEGER,
  role TEXT, source TEXT, ts INTEGER,
  scope TEXT DEFAULT 'owner', tainted INTEGER DEFAULT 0,
  content TEXT, redacted INTEGER DEFAULT 0, deleted_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS turns_seq ON turns(session, segment, seq);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session, seq);
CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts
  USING fts5(content, content='turns', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
  INSERT INTO turns_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS turns_ad AFTER DELETE ON turns BEGIN
  INSERT INTO turns_fts(turns_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;
CREATE TRIGGER IF NOT EXISTS turns_au AFTER UPDATE ON turns BEGIN
  INSERT INTO turns_fts(turns_fts, rowid, content) VALUES ('delete', old.id, old.content);
  INSERT INTO turns_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TABLE IF NOT EXISTS summaries (
  id INTEGER PRIMARY KEY, session TEXT, segment TEXT,
  turn_from INTEGER, turn_to INTEGER, body TEXT, structured_json TEXT,
  created INTEGER, stale INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sources (
  derived_kind TEXT, derived_id INTEGER, turn_id INTEGER, note TEXT
);
CREATE INDEX IF NOT EXISTS sources_derived ON sources(derived_kind, derived_id);
CREATE INDEX IF NOT EXISTS sources_turn ON sources(turn_id);
CREATE TABLE IF NOT EXISTS facts (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'fact', text TEXT NOT NULL,
  subject TEXT, predicate TEXT, object TEXT,
  scope TEXT NOT NULL DEFAULT 'owner', project TEXT,
  status TEXT NOT NULL DEFAULT 'active', confidence REAL DEFAULT 0.8,
  salience REAL DEFAULT 0.5, created INTEGER, updated INTEGER,
  last_used INTEGER, use_count INTEGER DEFAULT 0, shown_count INTEGER DEFAULT 0,
  expires INTEGER, superseded_by TEXT, tainted INTEGER DEFAULT 0,
  trigger TEXT, repeat INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS facts_status ON facts(status);
CREATE INDEX IF NOT EXISTS facts_kind ON facts(kind);
CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts
  USING fts5(text, content='facts', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
  INSERT INTO facts_fts(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
  INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
END;
CREATE TRIGGER IF NOT EXISTS facts_au AFTER UPDATE ON facts BEGIN
  INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
  INSERT INTO facts_fts(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TABLE IF NOT EXISTS fact_events (
  ts INTEGER, fact_id TEXT, event TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS fact_events_fact ON fact_events(fact_id);
"""

#: FTS5 stop tokens: short and structural words add noise, not recall.
_STOP = {
    "the", "and", "for", "you", "your", "with", "that", "this", "have",
    "was", "were", "are", "but", "not", "can", "could", "would", "should",
    "what", "when", "where", "which", "who", "how", "why", "did", "does",
    "about", "into", "from", "then", "than", "them", "they", "there", "here",
    "please", "thanks", "thank", "hey", "hello", "okay", "just", "like",
}


def enabled() -> bool:
    """Ingestion is on unless ``FREEDA_ARCHIVE=0``."""
    return os.environ.get("FREEDA_ARCHIVE", "1").strip() != "0"


def archive_path(principal: str = session_model.OWNER) -> Path:
    return paths.principal_root(str(principal or session_model.OWNER)) / "archive.db"


def _note_snapshot_change(principal: str, *, fact_ids: Iterable[str] = (),
                          summary_ids: Iterable[Any] = (),
                          all_: bool = False) -> None:
    """Evict cached snapshots that referenced a changed summary or fact (§14)."""
    try:
        from . import snapshot

        snapshot.invalidate(principal, fact_ids=fact_ids,
                            summary_ids=summary_ids, all_=all_)
    except Exception:  # noqa: BLE001 - cache upkeep must never break a forget
        pass


@contextmanager
def _connect(principal: str) -> Iterator[sqlite3.Connection]:
    path = archive_path(principal)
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
    """Add columns introduced after a database was first created (idempotent)."""
    try:
        cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(sources)")}
    except sqlite3.Error:
        return
    if cols and "note" not in cols:
        conn.execute("ALTER TABLE sources ADD COLUMN note TEXT")


# --------------------------------------------------------------------------- ingestion

def _flatten(content: Any) -> str:
    """Flatten a message ``content`` (string or block list) into plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
                elif block.get("type") == "json" and block.get("json") is not None:
                    parts.append(json.dumps(block["json"], ensure_ascii=False))
                elif block.get("type") == "tool_use" and block.get("name"):
                    parts.append(f"[tool: {block['name']}]")
            elif block is not None:
                parts.append(str(block))
        return "\n".join(parts)
    return "" if content is None else str(content)


def ingest_turn(principal: str, *, session: str, segment: str, seq: int,
                role: str, content: str, source: str = "",
                ts: Optional[float] = None, scope: str = "owner",
                tainted: bool = False) -> bool:
    """Redact and store one turn. Idempotent on ``(session, segment, seq)``.

    Returns ``True`` when a new row was written. The content is redacted even
    when the row already exists, so a re-ingest after a rule change re-writes
    the stored text (the unique index keeps it idempotent).
    """
    if not enabled():
        return False
    if not session or not segment:
        return False
    safe, counts = redact.redact(content or "")
    redacted = 1 if counts else 0
    stamp = int(ts if ts is not None else time.time())
    with WRITE_LOCK, _connect(principal) as conn:
        row = conn.execute(
            "SELECT id FROM turns WHERE session=? AND segment=? AND seq=?",
            (session, segment, int(seq))).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE turns SET role=?, source=?, ts=?, scope=?, tainted=?, "
                "content=?, redacted=? WHERE id=?",
                (role, source, stamp, scope, 1 if tainted else 0, safe,
                 redacted, row["id"]))
            return False
        conn.execute(
            "INSERT INTO turns(session, segment, seq, role, source, ts, scope, "
            "tainted, content, redacted) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (session, segment, int(seq), role, source, stamp, scope,
             1 if tainted else 0, safe, redacted))
        return True


def ingest_rows(principal: str, session: str, segment: str,
                rows: Iterable[Mapping[str, Any]], *, base: int = 0,
                default_scope: str = "owner") -> int:
    """Ingest an ordered list of ``{role, source, content, ts, tainted}`` rows."""
    added = 0
    for offset, row in enumerate(rows):
        if not isinstance(row, Mapping):
            continue
        if ingest_turn(
                principal, session=session, segment=segment, seq=base + offset,
                role=str(row.get("role") or ""),
                source=str(row.get("source") or ""),
                content=str(row.get("content") or ""),
                ts=row.get("ts"), scope=str(row.get("scope") or default_scope),
                tainted=bool(row.get("tainted"))):
            added += 1
    return added


def _journal_rows(path: Path) -> list[dict[str, Any]]:
    """Parse a PyClaw v3 event journal into archive rows.

    Only ``message`` records become rows; the ``session`` header, ``parentId``
    and any other journal records are skipped. ``*.bak`` backups are ignored
    by the callers.
    """
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("type") != "message":
            continue
        message = entry.get("message") or {}
        role = str(message.get("role") or "")
        if not role:
            continue
        source = role
        if role == "tool":
            name = str(message.get("name") or entry.get("name") or "")
            source = f"tool:{name}" if name else "tool"
        rows.append({
            "role": role,
            "source": source,
            "content": _flatten(message.get("content")),
            "ts": entry.get("ts") or entry.get("timestamp"),
        })
    return rows


def ingest_pyclaw(principal: str, session: str, path: Path, *,
                  base: int = 0) -> int:
    """Ingest one PyClaw transcript file. ``*.bak`` backups are skipped."""
    path = Path(path)
    if path.name.endswith(".bak") or not path.name.endswith(".jsonl"):
        return 0
    return ingest_rows(principal, session, path.name, _journal_rows(path),
                       base=base)


def _code_rows(conv: str) -> list[dict[str, Any]]:
    from freeda_app.runtime import code_backend

    rows: list[dict[str, Any]] = []
    for turn in code_backend.read_turns(conv):
        role = str(turn.get("role") or "")
        if not role or role == "compaction":
            role = "summary" if role == "compaction" else role
        source = role
        tools = turn.get("tools")
        if role == "assistant" and tools:
            source = "assistant"
        rows.append({
            "role": role,
            "source": source,
            "content": str(turn.get("content") or ""),
            "ts": turn.get("ts"),
        })
    return rows


def ingest_code(principal: str, conv: str, *, base: int = 0) -> int:
    """Ingest one code-mode conversation log."""
    from freeda_app.runtime import code_backend

    return ingest_rows(principal, conv, session_model.segment_name(conv),
                       _code_rows(conv), base=base)


def _register_subagent_session(session: str, *, parent: str, principal: str,
                               project: str = "", title: str = "") -> None:
    """Record a sub-agent run in the session index, hidden, with its parent (§11.2).

    A native ``code_task`` has no PyClaw transcript file of its own, so it never
    reaches a workspace listing; the entry exists so the archive can mark its
    turns hidden, the session model can name the spawning session, and recall can
    still reach it. Best effort: a session-index failure must never lose the rows.
    """
    try:
        from freeda_app.runtime import freeda_sessions

        freeda_sessions.patch(
            session,
            title=title or f"code task {session}",
            kind=session_model.KIND_INTERNAL,
            visibility=session_model.VISIBILITY_HIDDEN,
            principal=str(principal or session_model.OWNER),
            parent=str(parent or "") or None,
            project=str(project or "") or None,
        )
    except Exception as exc:  # noqa: BLE001 - the archive rows still land
        print(f"[freeda] sub-agent session index skipped: "
              f"{type(exc).__name__}: {exc}", flush=True)


def ingest_subagent(principal: str, *, session: str, parent: str = "",
                    rows: Iterable[Mapping[str, Any]] = (), segment: str = "",
                    project: str = "", title: str = "") -> int:
    """Ingest a sub-agent run as a hidden session whose ``parent`` is set.

    Spec §11.2/§22.6: a sub-agent run (a native ``code_task``) is hidden from the
    workspace but still searchable, and its turns carry the spawning session so
    provenance and the nested timeline can be rebuilt. Idempotent on
    ``(session, segment, seq)`` like every other ingestion.
    """
    if not enabled() or not session:
        return 0
    pid = str(principal or session_model.OWNER)
    _register_subagent_session(session, parent=parent, principal=pid,
                               project=project, title=title)
    seg = segment or session_model.segment_name(session)
    return ingest_rows(pid, session, seg, rows)


def newest_turn_id(principal: str, session: str, *,
                   role: str = "") -> Optional[int]:
    """The id of the newest archived turn in ``session`` (optionally by role).

    Used at a live turn boundary so a fact extracted from the owner's own turn
    can point at the concrete archived row rather than only a note (§13.4
    provenance). Deleted (forgotten) rows are ignored.
    """
    if not session or not archive_path(principal).exists():
        return None
    try:
        with _connect(principal) as conn:
            sql = "SELECT id FROM turns WHERE session=? AND deleted_at IS NULL"
            params: list[Any] = [str(session)]
            if role:
                sql += " AND role=?"
                params.append(str(role))
            sql += " ORDER BY id DESC LIMIT 1"
            row = conn.execute(sql, params).fetchone()
    except sqlite3.Error:
        return None
    return int(row["id"]) if row is not None else None


def ingest_live(principal: str, *, session: str,
                path: Any) -> Optional[int]:
    """Ingest one live transcript at a turn boundary; return its newest turn id.

    The client calls this once a turn has finished (never mid-turn) so a fact
    extracted from the owner's words carries a concrete ``sources.turn_id``.
    Idempotent: a re-ingest updates existing rows in place. Returns ``None``
    when ingestion is disabled or the transcript cannot be read.
    """
    if not enabled() or not session or not path:
        return None
    try:
        ingest_pyclaw(principal, session, Path(path))
    except Exception as exc:  # noqa: BLE001 - provenance must never break a turn
        print(f"[freeda] live ingestion skipped: {type(exc).__name__}: {exc}",
              flush=True)
    return newest_turn_id(principal, session, role="user")


def ingest_all(principal: str = session_model.OWNER, *,
               include_hidden: bool = True) -> dict[str, int]:
    """Ingest every transcript the principal owns; return counts.

    Chat transcripts come from ``freeda_sessions`` (hidden ones included),
    project conversations from ``code_backend``. Each physical file is a
    segment with its own ``seq`` base, so ``(session, segment, seq)`` stays the
    idempotency key across rotations.
    """
    if not enabled():
        return {"pyclaw": 0, "code": 0}
    pid = str(principal or session_model.OWNER)
    counts = {"pyclaw": 0, "code": 0}
    try:
        from freeda_app.runtime import freeda_sessions
        rows = freeda_sessions.list_sessions(pid, include_hidden=include_hidden)
        for row in rows:
            if not row.get("id"):
                continue
            if str(row.get("principal") or session_model.OWNER) != pid:
                continue
            path = freeda_sessions.session_path(row["name"])
            counts["pyclaw"] += ingest_pyclaw(pid, str(row["id"]), path)
    except Exception as exc:  # noqa: BLE001 - ingestion must never break a turn
        print(f"[freeda] pyclaw ingestion skipped: {type(exc).__name__}: {exc}",
              flush=True)
    try:
        from freeda_app.runtime import code_backend
        for conv in code_backend.all_conversation_ids(
                include_hidden=include_hidden, principal=pid):
            counts["code"] += ingest_code(pid, conv)
    except Exception as exc:  # noqa: BLE001
        print(f"[freeda] code ingestion skipped: {type(exc).__name__}: {exc}",
              flush=True)
    return counts


# --------------------------------------------------------------------------- summaries + provenance

def add_summary(principal: str, *, session: str, segment: str,
                turn_from: int, turn_to: int, body: str,
                structured_json: str = "",
                turn_ids: Optional[Sequence[int]] = None) -> int:
    """Insert a segment summary and record which turns it derives from."""
    raw = str(body or "")
    safe, counts = redact.redact(raw)
    with WRITE_LOCK, _connect(principal) as conn:
        cur = conn.execute(
            "INSERT INTO summaries(session, segment, turn_from, turn_to, body, "
            "structured_json, created, stale) VALUES(?,?,?,?,?,?,?,0)",
            (session, segment, int(turn_from), int(turn_to), safe,
             str(structured_json or ""), int(time.time())))
        summary_id = int(cur.lastrowid)
        for turn_id in turn_ids or ():
            conn.execute(
                "INSERT INTO sources(derived_kind, derived_id, turn_id) "
                "VALUES('summary', ?, ?)", (summary_id, int(turn_id)))
        del counts
    return summary_id


def summaries_for(principal: str, session: str = "",
                  *, include_stale: bool = False) -> list[dict[str, Any]]:
    if not archive_path(principal).exists():
        return []
    where = ["1=1"]
    values: list[Any] = []
    if session:
        where.append("session = ?")
        values.append(session)
    if not include_stale:
        where.append("stale = 0")
    with _connect(principal) as conn:
        rows = conn.execute(
            "SELECT id, session, segment, turn_from, turn_to, body, "
            "structured_json, created, stale FROM summaries WHERE "
            + " AND ".join(where) + " ORDER BY id", values).fetchall()
    return [dict(r) for r in rows]


def summary_scopes(principal: str, *, session: str = "") -> dict[int, list[str]]:
    """The distinct turn scopes behind each non-stale summary.

    Summaries carry no scope of their own, so the scope a reader may see is the
    scope of the turns they cover. A summary is treated as owner-only when its
    covered turns are gone (forgotten), so a non-owner never reads it.
    """
    if not archive_path(principal).exists():
        return {}
    where = ["su.stale = 0"]
    values: list[Any] = []
    if session:
        where.append("su.session = ?")
        values.append(session)
    sql = (
        "SELECT su.id AS id, t.scope AS scope FROM summaries su "
        "LEFT JOIN turns t ON t.session = su.session "
        "AND t.seq >= su.turn_from AND t.seq <= su.turn_to "
        "AND t.deleted_at IS NULL WHERE " + " AND ".join(where))
    out: dict[int, list[str]] = {}
    try:
        with _connect(principal) as conn:
            rows = conn.execute(sql, values).fetchall()
    except sqlite3.Error:
        return {}
    for row in rows:
        sid = int(row["id"])
        scope = str(row["scope"] or "")
        bucket = out.setdefault(sid, [])
        if scope and scope not in bucket:
            bucket.append(scope)
    return out


def summary_sources(principal: str, summary_id: int) -> list[int]:
    with _connect(principal) as conn:
        rows = conn.execute(
            "SELECT turn_id FROM sources WHERE derived_kind='summary' AND derived_id=?",
            (int(summary_id),)).fetchall()
    return [int(r["turn_id"]) for r in rows]


def mark_stale(principal: str, summary_ids: Iterable[int]) -> int:
    ids = [int(i) for i in summary_ids]
    if not ids:
        return 0
    placeholders = ",".join("?" for _ in ids)
    with WRITE_LOCK, _connect(principal) as conn:
        cur = conn.execute(
            f"UPDATE summaries SET stale=1 WHERE id IN ({placeholders})", ids)
        count = cur.rowcount
    _note_snapshot_change(principal, summary_ids=ids)
    return count


def rebuild_fts(principal: str) -> None:
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute("INSERT INTO turns_fts(turns_fts) VALUES('rebuild')")


# --------------------------------------------------------------------------- scan

def scan_transcripts(paths_: Optional[Iterable[Path]] = None) -> dict[str, Any]:
    """One-time redaction scan: report counts/locations, never values.

    Scans ``~/.pyclaw/sessions/*.jsonl`` (skipping ``*.bak``) and the aimemory
    database. Returns ``{"files": {name: counts}, "totals": {...}}``.
    """
    if paths_ is None:
        paths_ = _default_transcripts()
    files: dict[str, dict[str, int]] = {}
    totals: dict[str, int] = {}
    for path in paths_:
        path = Path(path)
        if path.name.endswith(".bak"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        counts = redact.scan(text)
        if counts:
            files[path.name] = counts
            for key, value in counts.items():
                totals[key] = totals.get(key, 0) + value
    aimemory = _scan_aimemory()
    if aimemory:
        files["aimemory.db"] = aimemory
        for key, value in aimemory.items():
            totals[key] = totals.get(key, 0) + value
    return {"files": files, "totals": totals}


def _default_transcripts() -> list[Path]:
    try:
        from freeda_app.runtime import freeda_sessions

        directory = freeda_sessions.session_dir()
    except Exception:  # noqa: BLE001
        return []
    try:
        return [p for p in sorted(directory.iterdir()) if p.suffix == ".jsonl"]
    except OSError:
        return []


def _scan_aimemory(db_path: Optional[Path] = None) -> dict[str, int]:
    path = Path(db_path) if db_path else _facade()._aimemory_path()
    if not path.exists():
        return {}
    try:
        conn = sqlite3.connect(str(path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT content, tags FROM memories").fetchall()
        conn.close()
    except sqlite3.Error:
        return {}
    totals: dict[str, int] = {}
    for row in rows:
        counts = redact.scan(f"{row['content']}\n{row['tags']}")
        for key, value in counts.items():
            totals[key] = totals.get(key, 0) + value
    return totals


# --------------------------------------------------------------------------- CLI

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="freeda-archive",
                                     description="Freeda memory scan and forgetting")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="report secrets in old transcripts (counts only)")
    scan.add_argument("--principal", default=session_model.OWNER)

    ingest = sub.add_parser("ingest", help="ingest transcripts into archive.db")
    ingest.add_argument("--principal", default=session_model.OWNER)

    forget = sub.add_parser("forget", help="cascade-forget a query")
    forget.add_argument("query")
    forget.add_argument("--principal", default=session_model.OWNER)
    forget.add_argument("--confirm", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "scan":
        report = scan_transcripts()
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    if args.command == "ingest":
        print(json.dumps(ingest_all(args.principal), ensure_ascii=False))
        return 0
    if args.command == "forget":
        outcome = forget(args.principal, query=args.query, confirm=args.confirm)
        print(json.dumps(outcome, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())

# Re-exported lazily (PEP 562): the leaves reach store helpers back in this
# module, so top-level imports here would circularly break a direct leaf
# import.
_LEAF_NAMES = {'_allowed_scopes': 'freeda_core.archive_read', '_fts_query': 'freeda_core.archive_read', '_hidden': 'freeda_core.archive_read', '_result': 'freeda_core.archive_read', '_scope_clause': 'freeda_core.archive_read', '_turn_dict': 'freeda_core.archive_read', 'count_turns': 'freeda_core.archive_read', 'get_turn': 'freeda_core.archive_read', 'read_range': 'freeda_core.archive_read', 'search': 'freeda_core.archive_read', 'tool_calls': 'freeda_core.archive_read', 'turns_between': 'freeda_core.archive_read', '_aimemory_path': 'freeda_core.archive_forget', '_forget_preview': 'freeda_core.archive_forget', 'forget': 'freeda_core.archive_forget', 'forget_aimemory': 'freeda_core.archive_forget'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module object: internal calls to the leaves'
    re-exported names resolve through the facade so tests that monkeypatch
    them keep working."""
    import sys
    return sys.modules[__name__]
