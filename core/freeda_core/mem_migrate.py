"""One-shot migration of the legacy aimemory store into the tiers store.

Extracted from ``mem``: reads the old ``aimemory`` SQLite database and re-enters
its rows through ``remember``. Imported back into ``mem`` for the CLI and the
facade; that circular pair is safe because ``mem`` only imports this module at
its end.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

import os
import time

from freeda_core.mem import KINDS, WRITE_LOCK, _connect, _store_exists, remember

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

