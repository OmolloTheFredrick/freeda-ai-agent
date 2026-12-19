"""Local SQLite store for parsed M-PESA messages."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

DB_PATH = Path(os.path.expanduser(os.environ.get("FREEDA_MPESA_DB") or "~/.freeda/mpesa.sqlite3"))


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(DB_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    os.chmod(DB_PATH, 0o600)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY,
        dedupe_key TEXT NOT NULL UNIQUE,
        reference TEXT NOT NULL,
        type TEXT NOT NULL,
        amount TEXT NOT NULL,
        balance TEXT,
        counterparty TEXT,
        phone TEXT,
        transaction_time TEXT,
        received_at TEXT NOT NULL,
        sender TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mpesa_tx_time ON transactions(transaction_time, received_at)")
    _migrate_dedupe(conn)
    try:
        os.chmod(DB_PATH.with_name(DB_PATH.name + "-wal"), 0o600)
    except FileNotFoundError:
        pass
    return conn


def _migrate_dedupe(conn: sqlite3.Connection) -> None:
    """One-time move to reference-based dedupe keys, dropping duplicates.

    Older rows keyed on reference+text, so one event reported by two senders
    (a Safaricom confirmation and a KCB notice) was stored twice. Re-key every
    row on its reference and delete the extras, so the duplicate cannot return.
    """
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    if conn.execute("SELECT 1 FROM meta WHERE key = 'dedupe_scheme'").fetchone():
        return
    from freeda_app.integrations.mpesa_parser import dedupe_key

    rows = conn.execute("SELECT id, reference FROM transactions ORDER BY id").fetchall()
    seen: set[str] = set()
    keep: list[tuple[str, int]] = []
    drop: list[int] = []
    for rid, reference in rows:
        key = dedupe_key(reference)
        if key in seen:
            drop.append(rid)
        else:
            seen.add(key)
            keep.append((key, rid))
    for rid in drop:                      # delete first: frees the UNIQUE slots
        conn.execute("DELETE FROM transactions WHERE id = ?", (rid,))
    for key, rid in keep:
        conn.execute("UPDATE transactions SET dedupe_key = ? WHERE id = ?", (key, rid))
    conn.execute("INSERT INTO meta (key, value) VALUES ('dedupe_scheme', 'ref')")


@contextmanager
def _database():
    conn = _connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def insert_transaction(row: dict[str, Any]) -> bool:
    with _database() as conn:
        cur = conn.execute("""INSERT OR IGNORE INTO transactions
            (dedupe_key, reference, type, amount, balance, counterparty, phone,
             transaction_time, received_at, sender)
            VALUES (:dedupe_key, :reference, :type, :amount, :balance, :counterparty,
             :phone, :transaction_time, :received_at, :sender)""", row)
        return cur.rowcount == 1


def ingest(sender: str, body: str, received_at_ms: int | None = None) -> dict[str, Any]:
    from freeda_app.integrations.mpesa_parser import parse_mpesa_sms

    row = parse_mpesa_sms(sender, body, received_at_ms)
    if row is None:
        return {"accepted": False, "reason": "not a recognized M-PESA transaction"}
    inserted = insert_transaction(row)
    return {"accepted": True, "duplicate": not inserted, "reference": row["reference"]}


def notice_for_reference(reference: str) -> dict[str, Any] | None:
    """The safe, derived fields of one stored transaction, for a notice.

    Returns ``type``, ``amount``, ``counterparty``, ``phone`` and times — never
    the raw SMS body. ``None`` when the reference is not stored.
    """
    if not reference:
        return None
    with _database() as conn:
        row = conn.execute(
            """SELECT reference, type, amount, counterparty, phone, transaction_time, received_at
                 FROM transactions WHERE reference = ? LIMIT 1""",
            (str(reference),),
        ).fetchone()
    return dict(row) if row else None


def query(start: str = "", end: str = "", kind: str = "", query_text: str = "", limit: int = 100) -> list[dict[str, Any]]:
    clauses, args = [], []
    if start:
        clauses.append("COALESCE(transaction_time, received_at) >= ?")
        args.append(start)
    if end:
        clauses.append("COALESCE(transaction_time, received_at) <= ?")
        args.append(end)
    if kind:
        clauses.append("type = ?")
        args.append(kind)
    if query_text:
        clauses.append("(counterparty LIKE ? OR phone LIKE ? OR reference LIKE ?)")
        pattern = f"%{query_text}%"
        args.extend([pattern] * 3)
    sql = "SELECT reference,type,amount,balance,counterparty,phone,transaction_time,received_at FROM transactions"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY COALESCE(transaction_time, received_at) DESC LIMIT ?"
    args.append(max(1, min(int(limit), 500)))
    with _database() as conn:
        return [dict(row) for row in conn.execute(sql, args)]


def stats() -> dict[str, Any]:
    with _database() as conn:
        count, amount = conn.execute("SELECT COUNT(*), COALESCE(SUM(CAST(amount AS REAL)),0) FROM transactions").fetchone()
        latest = conn.execute("SELECT MAX(COALESCE(transaction_time,received_at)) FROM transactions").fetchone()[0]
    return {"count": count, "sum_amount": f"{amount:.2f}", "latest": latest}
