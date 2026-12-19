"""The transaction store: reference-based dedupe and its one-time migration."""
from __future__ import annotations

import sqlite3

from freeda_app.integrations import mpesa_store

_OLD_DDL = """CREATE TABLE transactions (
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
)"""


def _legacy_db(path, rows) -> None:
    con = sqlite3.connect(path)
    con.execute(_OLD_DDL)
    con.executemany(
        "INSERT INTO transactions (dedupe_key, reference, type, amount, received_at, sender) "
        "VALUES (?, ?, ?, ?, ?, ?)", rows)
    con.commit()
    con.close()


def test_migration_is_idempotent_and_drops_duplicate_references(tmp_path, monkeypatch):
    db = tmp_path / "mpesa.sqlite3"
    monkeypatch.setattr(mpesa_store, "DB_PATH", db)
    _legacy_db(db, [
        ("old-a", "UKP2530DLM", "received", "650.00", "2026-11-25T21:49:00+00:00", "MPESA"),
        ("old-b", "UKP2530DLM", "received", "650.00", "2026-11-25T21:49:00+00:00", "KCB"),
    ])
    # The store opens the file, migrates the keys and removes the double count.
    assert mpesa_store.stats()["count"] == 1
    assert mpesa_store.stats()["count"] == 1      # idempotent on the next open
    # A later message about the same event is still recognised as a duplicate.
    result = mpesa_store.ingest(
        "MPESA",
        "UKP2530DLM Confirmed. You have received Ksh650.00 from KCB 1 501901 on 25/11/26 "
        "at 9:49 PM New M-PESA balance is Ksh653.74. See all your balances now https://saf.cx/x.",
    )
    assert result["accepted"] is True and result["duplicate"] is True
    assert mpesa_store.stats()["count"] == 1


def test_distinct_references_are_kept(tmp_path, monkeypatch):
    db = tmp_path / "mpesa.sqlite3"
    monkeypatch.setattr(mpesa_store, "DB_PATH", db)
    a = mpesa_store.ingest("MPESA", "AAA1111111 Confirmed. Kshs10.00 sent to X 0712000000 on "
                                    "25/11/26 at 1:00 PM. New M-PESA balance is Ksh90.00.")
    b = mpesa_store.ingest("MPESA", "BBB2222222 Confirmed. Kshs20.00 sent to Y 0713000000 on "
                                    "25/11/26 at 2:00 PM. New M-PESA balance is Ksh70.00.")
    assert a["accepted"] and not a.get("duplicate")
    assert b["accepted"] and not b.get("duplicate")
    assert mpesa_store.stats()["count"] == 2
