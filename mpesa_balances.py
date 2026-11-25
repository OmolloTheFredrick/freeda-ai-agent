"""Track M-PESA ecosystem balances from service SMS.

Confirmation SMS carry balances next to (or instead of) transactions: the M-PESA
wallet, the Pochi wallet, KCB M-PESA, M-Shwari deposit and lock savings, and
ZIIDI. This module reads those balance lines out of a message — from the phone
gateway or the Mac Messages reader — and keeps a small history in the same local
SQLite file the transaction store uses, so Freeda can answer "what is my
balance?".

It writes only to Freeda's own database. Message text is never stored: only the
account name, the parsed figure and the moment.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

DB_PATH = Path(os.path.expanduser(os.environ.get("FREEDA_MPESA_DB") or "~/.freeda/mpesa.sqlite3"))

_CUR = r"(?:Kshs?\.?|KSh\.?|KES\.?)?"
_AMT = r"([\d,]+(?:\.\d{1,2})?)"

# (account, pattern). Patterns are tried in order; the first match for an
# account wins, so the more specific form (Pochi, the KCB ";" layout) comes
# before the generic one.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("M-PESA Pochi",
     re.compile(r"M-?PESA\s+Pochi\s+Account\s*:?\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("M-PESA",
     re.compile(r"new\s+M-?PESA\s+balance\s+is\s*:?\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("M-PESA",
     re.compile(r"M-?PESA\s+Account\s*:?\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("KCB M-PESA",
     re.compile(r"KCB\s+M-?PESA\s+balance\s+is\s*:?\s*[^;]*;\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("KCB M-PESA",
     re.compile(r"KCB\s+M-?PESA\s+balance\s+is\s*:?\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("M-Shwari Deposit",
     re.compile(r"M-?Shwari\s+Deposit\s+Account\s+balance\s+is\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("M-Shwari Lock Savings",
     re.compile(r"Lock\s+Savings\s+account\s+balance\s+is\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("ZIIDI",
     re.compile(r"ZIIDI\s+investment\s+balance\s+is\s*" + _CUR + r"\s*" + _AMT, re.I)),
    ("KCB Account",
     re.compile(r"actual\s+balance\s*" + _CUR + r"\s*" + _AMT, re.I)),
)

_REF = re.compile(r"\b(?=[A-Z0-9]{8,12}\b)(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)([A-Z0-9]{8,12})\b", re.I)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(DB_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    os.chmod(DB_PATH, 0o600)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS balances (
        id INTEGER PRIMARY KEY,
        account TEXT NOT NULL,
        balance TEXT NOT NULL,
        reference TEXT,
        as_of TEXT,
        sender TEXT,
        dedupe_key TEXT NOT NULL UNIQUE
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mpesa_balance_acct ON balances(account, as_of)")
    try:
        os.chmod(DB_PATH.with_name(DB_PATH.name + "-wal"), 0o600)
    except FileNotFoundError:
        pass
    return conn


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _amount(raw: str) -> str | None:
    try:
        return str(Decimal(raw.replace(",", "")).quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return None


def parse_balances(sender: str, body: str) -> list[dict[str, Any]]:
    """Every account balance named in one message, or ``[]`` for other SMS.

    Returns ``{"account", "balance", "reference"}`` dicts; ``balance`` is a
    normalised decimal string such as ``"1234.00"``.
    """
    text = " ".join(str(body or "").split())
    if not text:
        return []
    reference = _REF.search(text)
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for account, pattern in _PATTERNS:
        if account in seen:
            continue
        match = pattern.search(text)
        if not match:
            continue
        value = _amount(match.group(1))
        if value is None:
            continue
        seen.add(account)
        found.append({"account": account, "balance": value,
                      "reference": reference.group(1) if reference else None})
    return found


def _key(account: str, balance: str, as_of: str) -> str:
    return hashlib.sha256(f"{account}|{balance}|{as_of}".encode("utf-8")).hexdigest()


def ingest(sender: str, body: str, received_at_ms: int | None = None) -> dict[str, Any]:
    """Store the balances named in a message; return counts only.

    ``received_at_ms`` is Unix milliseconds (the reader converts Apple time
    before calling) and becomes the snapshot's ``as_of``.
    """
    found = parse_balances(sender, body)
    if not found:
        return {"matched": 0, "stored": 0}
    if received_at_ms:
        stamp = datetime.fromtimestamp(int(received_at_ms) / 1000, timezone.utc).isoformat()
    else:
        stamp = datetime.now(timezone.utc).isoformat()
    stored = 0
    with _database() as conn:
        for item in found:
            cur = conn.execute(
                """INSERT OR IGNORE INTO balances
                   (account, balance, reference, as_of, sender, dedupe_key)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (item["account"], item["balance"], item["reference"], stamp,
                 str(sender or "")[:40], _key(item["account"], item["balance"], stamp)),
            )
            stored += 1 if cur.rowcount == 1 else 0
    return {"matched": len(found), "stored": stored}


def latest() -> list[dict[str, Any]]:
    """The most recent known balance for each account."""
    if not DB_PATH.is_file():
        return []
    with _database() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT b.account, b.balance, b.as_of, b.reference
                 FROM balances b
                WHERE b.id = (SELECT id FROM balances
                               WHERE account = b.account
                               ORDER BY as_of DESC, id DESC LIMIT 1)
                ORDER BY b.account""")]


def stats() -> dict[str, Any]:
    """Counts for the tool summary."""
    if not DB_PATH.is_file():
        return {"count": 0, "accounts": 0}
    with _database() as conn:
        count, accounts = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT account) FROM balances").fetchone()
    return {"count": count, "accounts": accounts}
