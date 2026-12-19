"""The per-principal long-term memory store (M2 of the memory-tiers plan).

Items live in the ``facts`` table of the principal's ``archive.db`` (base-plan
Phase 6, build brief §13.4: one store, no second database), with an FTS5 mirror
(``facts_fts``) over the item text, provenance rows in the shared ``sources``
table (``derived_kind='fact'``) and a ``fact_events`` history. Because the
database is per principal, a guest query can never reach owner rows; within one
root ``scope`` and ``tainted`` are applied **inside** the FTS query (mirroring
:mod:`freeda_core.archive`).

Typed items carry provenance, a status (proposed/active/superseded/stale/
rejected/done), usage counters and an optional expiry, so the tiers above can
rank, supersede and decay them rather than delete. Nothing sensitive is stored:
text is redacted on the way in with the same Phase 4 rule as the archive.

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional, Sequence

from . import archive, audit, paths, redact, session_model

#: One writer for the whole archive database (shared with ``freeda_core.archive``).
WRITE_LOCK = archive.WRITE_LOCK

#: Item kinds (tiers doc §3.3).
KINDS = ("fact", "preference", "lesson", "event", "intent", "project_note")
STATUSES = ("proposed", "active", "superseded", "stale", "rejected", "done")
#: Statuses that a default recall considers.
DEFAULT_STATUSES = ("active", "proposed")
#: Kinds durable enough to be promoted into the markdown memory on acceptance.
PROMOTABLE_KINDS = ("fact", "preference", "lesson")

# The store's schema (``facts``, ``facts_fts``, ``fact_events``) lives in
# :mod:`freeda_core.archive`, whose single writer owns ``archive.db`` and the
# ``sources`` table the facts draw their provenance from.


def enabled() -> bool:
    """Automatic memory (retrieval + extraction) is on unless ``FREEDA_MEMORY`` is off."""
    return os.environ.get("FREEDA_MEMORY", "on").strip().lower() not in ("0", "off", "no", "false")


def mem_path(principal: str = session_model.OWNER) -> Path:
    """The store's database: the principal's ``archive.db`` (brief §13.4)."""
    return archive.archive_path(principal)


def _legacy_path(principal: str) -> Path:
    """The pre-§13.4 ``memory.db`` a one-time migration may fold in."""
    return paths.principal_root(str(principal or session_model.OWNER)) / "memory.db"


#: Legacy stores already folded into ``archive.db``, keyed by path.
_folded: set[str] = set()


def new_id() -> str:
    return "m_" + secrets.token_hex(3)


@contextmanager
def _connect(principal: str) -> Iterator[sqlite3.Connection]:
    """The archive connection (one database, one writer)."""
    _fold_legacy(principal)
    with archive._connect(principal) as conn:
        yield conn


def _store_exists(principal: str) -> bool:
    """True once the store exists, folding a legacy ``memory.db`` in first."""
    _fold_legacy(principal)
    return mem_path(principal).exists()


def _note_snapshot_change(principal: str, *, fact_ids: Iterable[str] = (),
                          summary_ids: Iterable[Any] = (),
                          all_: bool = False) -> None:
    """Drop cached snapshots that referenced a changed item (§14).

    Phase 7 caches overviews keyed by the ids they were built from, so any
    status change to a source fact must evict the entries that named it. A
    **forget** passes ``all_`` because its blast radius is not always known by
    id. Kept best-effort: cache upkeep must never break a memory write.
    """
    try:
        from . import snapshot

        snapshot.invalidate(principal, fact_ids=fact_ids,
                            summary_ids=summary_ids, all_=all_)
    except Exception:  # noqa: BLE001 - invalidation is best-effort
        pass


def _fold_legacy(principal: str) -> None:
    """Fold a pre-§13.4 ``memory.db`` into ``archive.db`` once (idempotent)."""
    legacy = _legacy_path(principal)
    key = str(legacy)
    if key in _folded or not legacy.exists():
        _folded.add(key)
        return
    _folded.add(key)
    try:
        src = sqlite3.connect(str(legacy), timeout=10.0)
        src.row_factory = sqlite3.Row
        items = src.execute("SELECT * FROM mem").fetchall()
        provenance = _legacy_rows(src, "SELECT mem_id, turn_id, note FROM mem_sources")
        history = _legacy_rows(src, "SELECT ts, mem_id, event, detail FROM mem_events")
        src.close()
    except sqlite3.Error:
        return
    if not items:
        return
    with archive.WRITE_LOCK, archive._connect(principal) as conn:
        known = {str(r["id"]) for r in conn.execute("SELECT id FROM facts")}
        for row in items:
            fid = str(row["id"])
            if fid in known:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO facts(id, kind, text, scope, project, status, "
                "confidence, salience, created, updated, last_used, use_count, "
                "shown_count, expires, superseded_by, tainted, trigger, repeat) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fid, str(row["kind"] or "fact"), str(row["text"] or ""),
                 str(row["scope"] or "owner"), row["project"], str(row["status"] or "active"),
                 float(row["confidence"] or 0.8), float(row["salience"] or 0.5),
                 int(row["created"] or 0), int(row["updated"] or 0),
                 int(row["last_used"] or 0), int(row["use_count"] or 0),
                 int(row["shown_count"] or 0), int(row["expires"] or 0),
                 row["superseded_by"], int(row["tainted"] or 0), row["trigger"],
                 int(row["repeat"] or 0)))
        for row in provenance:
            conn.execute(
                "INSERT INTO sources(derived_kind, derived_id, turn_id, note) "
                "VALUES('fact', ?, ?, ?)",
                (str(row["mem_id"]), row["turn_id"], str(row["note"] or "")))
        for row in history:
            conn.execute(
                "INSERT INTO fact_events(ts, fact_id, event, detail) VALUES(?,?,?,?)",
                (int(row["ts"] or 0), str(row["mem_id"]), str(row["event"] or ""),
                 str(row["detail"] or "")))


def _legacy_rows(conn: sqlite3.Connection, sql: str) -> list[sqlite3.Row]:
    try:
        return conn.execute(sql).fetchall()
    except sqlite3.Error:
        return []


# --------------------------------------------------------------------------- query

def _match_expr(query: str) -> Optional[str]:
    """A tolerant FTS5 ``MATCH`` expression for free text, or ``None``.

    Reuses the aimemory query rewrite (natural language -> OR of prefixes) so a
    pasted question matches stored facts. Returns ``""`` for an empty query
    (meaning "list all"), ``None`` when nothing can match, and never a raw
    string that would raise an FTS syntax error.
    """
    import re

    text = str(query or "").strip()
    if not text:
        return ""
    expr = text
    try:
        from freeda_app.tools.freeda_memory import _rewrite_query

        expr = _rewrite_query(text)
    except Exception:  # noqa: BLE001 - the store must not depend on the client
        expr = text
    expr = str(expr or "").strip()
    # When the rewrite had nothing to work with it returns the input verbatim;
    # tokenise it ourselves so punctuation never reaches FTS5.
    if expr == text:
        toks = [t.lower() for t in re.findall(r"[A-Za-z0-9_]+", text)
                if len(t) >= 3]
        seen: list[str] = []
        for token in toks:
            if token not in seen:
                seen.append(token)
        if not seen:
            return None
        return " OR ".join(f'"{t}"' for t in seen[:12])
    return expr or None


def _allowed_scopes(principal: str) -> Optional[tuple[str, ...]]:
    """Scopes ``principal`` may read, or ``None`` for the owner fallback."""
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
    return f"AND m.scope IN ({placeholders})", list(scopes)


def default_scope() -> str:
    """The scope a write from the *current* principal should land in.

    Reads are filtered to the role's ``memory_scopes`` (:func:`_scope_clause`),
    so an ``owner`` default would make a family/partner's own note invisible to
    them. A non-owner defaults to their own ``role:<role>`` scope; the owner and
    compatibility mode keep ``owner``.
    """
    try:
        from . import access

        role = str(getattr(access.effective(), "role", "") or "")
        if role in ("", "owner"):
            return "owner"
        cfg = access.load_config()
        role_cfg = cfg.roles.get(role) if cfg else None
        scopes = [str(s) for s in (getattr(role_cfg, "memory_scopes", ()) or ())]
    except Exception:  # noqa: BLE001 - a bad config must never block a write
        return "owner"
    own = f"role:{role}"
    if own in scopes:
        return own
    for scope in scopes:
        if scope.startswith("role:"):
            return scope
    return "owner"


# --------------------------------------------------------------------------- mapping

def _row(principal: str, row: sqlite3.Row, *, score: float = 0.0) -> dict[str, Any]:
    item = {
        "id": str(row["id"]),
        "kind": str(row["kind"] or "fact"),
        "text": str(row["text"] or ""),
        "subject": str(row["subject"] or ""),
        "predicate": str(row["predicate"] or ""),
        "object": str(row["object"] or ""),
        "scope": str(row["scope"] or "owner"),
        "project": str(row["project"] or ""),
        "status": str(row["status"] or "active"),
        "confidence": float(row["confidence"] or 0.0),
        "salience": float(row["salience"] or 0.0),
        "created": int(row["created"] or 0),
        "updated": int(row["updated"] or 0),
        "last_used": int(row["last_used"] or 0),
        "use_count": int(row["use_count"] or 0),
        "shown_count": int(row["shown_count"] or 0),
        "expires": int(row["expires"] or 0),
        "superseded_by": str(row["superseded_by"] or ""),
        "tainted": bool(row["tainted"]),
        "trigger": str(row["trigger"] or ""),
        "repeat": bool(row["repeat"] or 0),
        "score": float(score),
    }
    item["sources"] = sources(principal, item["id"])
    return item


def _decode(text: Any) -> str:
    """Redact one field; return the safe text (never raises)."""
    try:
        safe, _counts = redact.redact(str(text or ""))
        return safe
    except Exception:  # noqa: BLE001
        return str(text or "")


# --------------------------------------------------------------------------- write

def remember(principal: str, *, kind: str = "fact", text: str = "",
             subject: str = "", predicate: str = "", object: str = "",
             scope: str = "owner", project: str = "", source: str = "",
             explicit: bool = False, tainted: bool = False,
             confidence: float = 0.8, salience: float = 0.5,
             expires: Optional[int] = None, trigger: str = "",
             repeat: bool = False,
             turn_id: Optional[int] = None, note: str = "",
             ts: Optional[float] = None) -> dict[str, Any]:
    """Write one item through the §5 policy.

    An owner-explicit, untainted write is ``active`` at once. Anything inferred
    (``explicit=False``) or coming from a tainted turn is only ``proposed`` --
    the inbox decides (M4). Returns the stored item.
    """
    kind = str(kind or "fact").lower()
    if kind not in KINDS:
        kind = "fact"
    safe = _decode(text)
    if not safe.strip():
        raise ValueError("text is empty after redaction")
    status = "active" if (explicit and not tainted) else "proposed"
    now = int(ts if ts is not None else time.time())
    mem_id = new_id()
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute(
            "INSERT INTO facts(id, kind, text, subject, predicate, object, scope, "
            "project, status, confidence, salience, created, updated, last_used, "
            "use_count, shown_count, expires, superseded_by, tainted, trigger, repeat) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,0,?,?,?,?,?)",
            (mem_id, kind, safe, subject or None, predicate or None, object or None,
             scope or "owner", project or None, status,
             float(confidence), float(salience), now, now,
             int(expires or 0), None, 1 if tainted else 0, trigger or None,
             1 if repeat else 0))
        conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                     "VALUES(?,?,?,?)", (now, mem_id, "created", status))
        if turn_id is not None or note:
            conn.execute(
                "INSERT INTO sources(derived_kind, derived_id, turn_id, note) "
                "VALUES('fact', ?, ?, ?)",
                (mem_id, int(turn_id) if turn_id is not None else None,
                 note or (f"turn:{turn_id}" if turn_id is not None else source)))
    audit.record("remember", principal=principal, id=mem_id, kind=kind,
                 status=status, explicit=bool(explicit), tainted=bool(tainted))
    return get(principal, mem_id) or {"id": mem_id, "kind": kind, "text": safe,
                                      "status": status}


def add_source(principal: str, mem_id: str, *, turn_id: Optional[int] = None,
               note: str = "") -> None:
    with WRITE_LOCK, _connect(principal) as conn:
        if not conn.execute("SELECT 1 FROM facts WHERE id=?", (mem_id,)).fetchone():
            return
        conn.execute(
            "INSERT INTO sources(derived_kind, derived_id, turn_id, note) "
            "VALUES('fact', ?, ?, ?)",
            (mem_id, int(turn_id) if turn_id is not None else None, note))


def _entry_title(item: Mapping[str, Any]) -> str:
    """A short markdown entry title for a fact (falls back to its text)."""
    subject = str(item.get("subject") or "").strip()
    predicate = str(item.get("predicate") or "").strip()
    if subject and predicate:
        return f"{subject} {predicate}".strip()[:72]
    text = str(item.get("text") or "").strip()
    first = text.split(". ")[0].strip()
    title = first if 0 < len(first) <= 72 else text[:72]
    return title.strip() or text[:72]


def promote(principal: str, mem_id: str, *, target: str = "master",
            scope: str = "", actor: str = "") -> dict[str, Any]:
    """Promote an item into ``master.md`` (or ``contacts.md``) as a memory entry.

    Goes through :mod:`freeda_core.memory_files`, so the entry carries a source
    pointer back to the fact (``fact:<id>``). The writer applies the write
    policy: an untainted owner promotion commits directly, a **tainted** item is
    queued as a pending proposal instead and is never auto-promoted (§13.4).
    Returns ``{"promoted", "target", "reason", "proposal"}``.
    """
    item = get(principal, mem_id)
    if item is None:
        return {"promoted": False, "reason": "unknown", "target": "",
                "proposal": None}
    from . import memory_files

    pid = str(principal or session_model.OWNER)
    path = (memory_files.contacts_path(pid) if str(target) == "contacts"
            else memory_files.master_path(pid))
    result = memory_files.write_entry(
        path, title=_entry_title(item), body=str(item.get("text") or ""),
        scope=scope or str(item.get("scope") or "owner"),
        source=f"fact:{mem_id}", mode=memory_files.DIRECT,
        tainted=bool(item.get("tainted")), actor=actor or pid)
    committed = result.get("committed") is not None
    reason = "committed" if committed else (
        "tainted" if item.get("tainted") else "proposed")
    audit.record("promote", principal=principal, id=mem_id, target=target,
                 committed=committed)
    return {"promoted": committed, "target": str(path), "reason": reason,
            "proposal": result.get("proposal")}


def update(principal: str, mem_id: str, *, text: Optional[str] = None,
           status: Optional[str] = None, salience: Optional[float] = None,
           ts: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Edit an item's text (with redaction) and/or status; ``text`` re-indexes."""
    current = get(principal, mem_id)
    if current is None:
        return None
    now = int(ts if ts is not None else time.time())
    fields: list[str] = ["updated=?"]
    values: list[Any] = [now]
    if text is not None:
        safe = _decode(text)
        if not safe.strip():
            raise ValueError("text is empty after redaction")
        fields.append("text=?")
        values.append(safe)
    if status is not None:
        fields.append("status=?")
        values.append(str(status))
    if salience is not None:
        fields.append("salience=?")
        values.append(float(salience))
    values.append(mem_id)
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute(f"UPDATE facts SET {', '.join(fields)} WHERE id=?", values)
        conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                     "VALUES(?,?,?,?)",
                     (now, mem_id, "edited", str(status or "text")))
    return get(principal, mem_id)


def supersede(principal: str, old_id: str, new_id: str, *, ts: Optional[float] = None) -> bool:
    """Mark ``old_id`` superseded by ``new_id`` (a link is kept, nothing deleted)."""
    now = int(ts if ts is not None else time.time())
    with WRITE_LOCK, _connect(principal) as conn:
        cur = conn.execute(
            "UPDATE facts SET status='superseded', superseded_by=?, updated=? WHERE id=?",
            (new_id, now, old_id))
        if not cur.rowcount:
            return False
        conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                     "VALUES(?,?,?,?)", (now, old_id, "superseded", new_id))
    _note_snapshot_change(principal, fact_ids=(old_id, new_id))
    return True


def note_shown(principal: str, ids: Sequence[str]) -> int:
    ids = [str(i) for i in ids if i]
    if not ids:
        return 0
    with WRITE_LOCK, _connect(principal) as conn:
        placeholders = ",".join("?" for _ in ids)
        conn.execute(f"UPDATE facts SET shown_count = shown_count + 1 "
                     f"WHERE id IN ({placeholders})", ids)
    return len(ids)


def note_used(principal: str, ids: Sequence[str], *, ts: Optional[float] = None) -> int:
    ids = [str(i) for i in ids if i]
    if not ids:
        return 0
    now = int(ts if ts is not None else time.time())
    with WRITE_LOCK, _connect(principal) as conn:
        placeholders = ",".join("?" for _ in ids)
        conn.execute(f"UPDATE facts SET use_count = use_count + 1, last_used = ? "
                     f"WHERE id IN ({placeholders})", [now] + ids)
        for mem_id in ids:
            conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                         "VALUES(?,?,?,?)", (now, mem_id, "used", ""))
    return len(ids)


def fire_intent(principal: str, mem_id: str, *, keep: Optional[bool] = None,
                ts: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Record that an intent was shown, and retire it unless it repeats.

    A one-shot intent is marked ``done`` so it is mentioned once and then stops
    being recalled (X5); ``keep=True`` (or ``repeat`` at write time) leaves it
    active. Returns the updated item, or ``None`` for a non-intent.
    """
    current = get(principal, mem_id)
    if current is None or current["kind"] != "intent":
        return None
    now = int(ts if ts is not None else time.time())
    kept = bool(current.get("repeat")) if keep is None else bool(keep)
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute("UPDATE facts SET use_count = use_count + 1, last_used = ?, "
                     "updated = ? WHERE id = ?", (now, now, mem_id))
        conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                     "VALUES(?,?,?,?)",
                     (now, mem_id, "fired", "kept" if kept else "done"))
        if not kept:
            conn.execute("UPDATE facts SET status='done' WHERE id=?", (mem_id,))
            conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                         "VALUES(?,?,?,?)", (now, mem_id, "done", "fired once"))
    audit.record("intent_fired", principal=principal, id=mem_id, kept=kept)
    return get(principal, mem_id)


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


# --------------------------------------------------------------------------- inbox

def proposed(principal: str, *, k: int = 100) -> list[dict[str, Any]]:
    """Every item waiting for review (status ``proposed``), oldest first."""
    if not _store_exists(principal):
        return []
    try:
        with _connect(principal) as conn:
            rows = conn.execute(
                "SELECT * FROM facts WHERE status='proposed' ORDER BY created, rowid"
            ).fetchall()
    except sqlite3.Error:
        return []
    return [_row(principal, row) for row in rows[: max(1, int(k))]]


def pending_supersede(principal: str, mem_id: str) -> str:
    """The id a proposal would supersede when accepted, or ``""``."""
    for src in sources(principal, mem_id):
        note = str(src.get("note") or "")
        if note.startswith("supersedes:"):
            return note[len("supersedes:"):].strip()
    return ""


def accept(principal: str, mem_id: str, *, text: Optional[str] = None,
           ts: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Accept a proposal: apply any pending supersede, then make it active."""
    current = get(principal, mem_id)
    if current is None:
        return None
    target = pending_supersede(principal, mem_id)
    if text is not None:
        update(principal, mem_id, text=text, ts=ts)
    update(principal, mem_id, status="active", ts=ts)
    if target and target != mem_id:
        supersede(principal, target, mem_id, ts=ts)
    now = int(ts if ts is not None else time.time())
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                     "VALUES(?,?,?,?)", (now, mem_id, "accepted", target or ""))
    audit.record("inbox_accept", principal=principal, id=mem_id,
                 superseded=target or None, edited=text is not None)
    _note_snapshot_change(principal, fact_ids=(mem_id, target) if target else (mem_id,))
    return get(principal, mem_id)


def reject(principal: str, mem_id: str, *, ts: Optional[float] = None
           ) -> Optional[dict[str, Any]]:
    """Reject a proposal, keeping it for the record but out of recall."""
    current = get(principal, mem_id)
    if current is None:
        return None
    item = update(principal, mem_id, status="rejected", ts=ts)
    now = int(ts if ts is not None else time.time())
    with WRITE_LOCK, _connect(principal) as conn:
        conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                     "VALUES(?,?,?,?)", (now, mem_id, "rejected", ""))
    audit.record("inbox_reject", principal=principal, id=mem_id)
    _note_snapshot_change(principal, fact_ids=(mem_id,))
    return item


# --------------------------------------------------------------------------- forget

def _preview(principal: str, query: str, ids: Optional[Sequence[str]]) -> dict[str, int]:
    if not _store_exists(principal):
        return {"items": 0, "sources": 0}
    with _connect(principal) as conn:
        if ids:
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT id FROM facts WHERE id IN ({placeholders})", list(ids)).fetchall()
        else:
            match = _match_expr(query)
            if not match:
                return {"items": 0, "sources": 0}
            rows = conn.execute(
                "SELECT m.id FROM facts_fts JOIN facts m ON m.rowid = facts_fts.rowid "
                "WHERE facts_fts MATCH ?", (match,)).fetchall()
        mem_ids = [str(r["id"]) for r in rows]
        n_sources = 0
        if mem_ids:
            placeholders = ",".join("?" for _ in mem_ids)
            n_sources = int(conn.execute(
                f"SELECT COUNT(*) AS n FROM sources WHERE derived_kind='fact' "
                f"AND derived_id IN ({placeholders})", mem_ids).fetchone()["n"])
    return {"items": len(mem_ids), "sources": n_sources}


def forget(principal: str, *, query: str = "", ids: Optional[Sequence[str]] = None,
           confirm: bool = False) -> dict[str, Any]:
    """Delete matching items and their provenance. ``confirm`` gates the delete."""
    result: dict[str, Any] = {"items": [], "confirmed": bool(confirm)}
    if not confirm:
        result["preview"] = _preview(principal, query, ids)
        return result
    with WRITE_LOCK, _connect(principal) as conn:
        if ids:
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT id FROM facts WHERE id IN ({placeholders})", list(ids)).fetchall()
        else:
            match = _match_expr(query)
            if not match:
                return result
            rows = conn.execute(
                "SELECT m.id FROM facts_fts JOIN facts m ON m.rowid = facts_fts.rowid "
                "WHERE facts_fts MATCH ?", (match,)).fetchall()
        mem_ids = [str(r["id"]) for r in rows]
        for mem_id in mem_ids:
            conn.execute("DELETE FROM sources WHERE derived_kind='fact' AND derived_id=?",
                         (mem_id,))
            conn.execute("DELETE FROM fact_events WHERE fact_id=?", (mem_id,))
            conn.execute("DELETE FROM facts WHERE id=?", (mem_id,))
        conn.execute("INSERT INTO facts_fts(facts_fts) VALUES('rebuild')")
    result["items"] = mem_ids
    # A forget is broad and destructive: wipe the whole cache, not just entries
    # whose recorded ids we happened to match.
    _note_snapshot_change(principal, all_=True)
    audit.record("forget", principal=principal, gate="owner",
                 mem_items=len(mem_ids), mem_ids=mem_ids[:50],
                 query_hash=audit.arg_hash(query) if query else "")
    return result


# --------------------------------------------------------------------------- migration

def _aimemory_path() -> Path:
    raw = os.environ.get("FREEDA_AIMEMORY_DB")
    if raw:
        return Path(raw).expanduser()
    return Path(__file__).resolve().parent.parent / "recall" / "aimemory.db"


def _parse_iso(value: Any) -> int:
    text = str(value or "").strip()
    if not text:
        return int(time.time())
    try:
        from datetime import datetime

        return int(datetime.fromisoformat(text).timestamp())
    except ValueError:
        return int(time.time())


def migrate_aimemory(principal: str, *, db_path: Optional[Path] = None,
                     commit: bool = True) -> dict[str, Any]:
    """Copy the legacy aimemory rows into the facts store as active facts.

    Idempotent: each migrated row is recorded in ``fact_events`` with
    ``event='migrated'`` and ``detail=<aimemory id>``, so a second run skips it.
    """
    path = Path(db_path) if db_path else _aimemory_path()
    out: dict[str, Any] = {"migrated": 0, "skipped": 0, "available": path.exists()}
    if not path.exists():
        return out
    try:
        legacy = sqlite3.connect(str(path), timeout=10.0)
        legacy.row_factory = sqlite3.Row
        rows = legacy.execute(
            "SELECT id, content, tags, source, created_at FROM memories").fetchall()
        legacy.close()
    except sqlite3.Error as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out

    seen: set[str] = set()
    if _store_exists(principal):
        with _connect(principal) as conn:
            seen = {str(r["detail"]) for r in conn.execute(
                "SELECT detail FROM fact_events WHERE event='migrated'")}

    for row in rows:
        key = str(row["id"])
        if key in seen:
            out["skipped"] += 1
            continue
        if not commit:
            out["migrated"] += 1
            continue
        try:
            tags = json.loads(row["tags"] or "[]")
        except (TypeError, ValueError):
            tags = []
        kinds = [t for t in (tags if isinstance(tags, list) else []) if t in KINDS]
        kind = kinds[0] if kinds else "fact"
        try:
            item = remember(principal, kind=kind, text=str(row["content"] or ""),
                            explicit=True, confidence=0.8, salience=0.5,
                            ts=_parse_iso(row["created_at"]))
        except ValueError:
            out["skipped"] += 1
            continue
        with WRITE_LOCK, _connect(principal) as conn:
            conn.execute("INSERT INTO fact_events(ts, fact_id, event, detail) "
                         "VALUES(?,?,?,?)",
                         (int(time.time()), item["id"], "migrated", key))
            conn.execute(
                "INSERT INTO sources(derived_kind, derived_id, turn_id, note) "
                "VALUES('fact', ?, ?, ?)",
                (item["id"], None, f"aimemory:{key}"))
        out["migrated"] += 1
    return out


# --------------------------------------------------------------------------- CLI

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="freeda-mem",
                                     description="Freeda long-term memory store")
    parser.add_argument("--principal", default=session_model.OWNER)
    sub = parser.add_subparsers(dest="command")
    mi = sub.add_parser("migrate", help="migrate recall/aimemory.db into the facts store")
    mi.add_argument("--db", default="", help="aimemory database path")
    mi.add_argument("--yes", action="store_true", help="commit (default dry-run)")
    args = parser.parse_args(argv)
    if args.command == "migrate":
        result = migrate_aimemory(args.principal,
                                  db_path=Path(args.db) if args.db else None,
                                  commit=bool(args.yes))
        print(json.dumps(result, indent=2))
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
