"""The Mac Messages reader for M-PESA SMS (iPhone route).

iOS gives no app the SMS inbox, so an iPhone forwards its SMS to the Mac through
Text Message Forwarding and the reader copies matches out of
``~/Library/Messages/chat.db`` into the local M-PESA store. These tests use a
fixture database — the real one needs Full Disk Access and is never touched.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from freeda_app.integrations import mpesa_balances
from freeda_app.integrations import mpesa_messages
from freeda_app.integrations import mpesa_store

SENT = ("QGH7ABCD12 Confirmed. Kshs500.00 sent to JOHN DOE 0712345678 "
        "on 25/11/26 at 11:30 AM. New M-PESA balance is Kshs1,234.00.")
RECEIVED = ("QGH7ABCD13 Confirmed. You have received Kshs1,000.00 from JANE DOE "
            "0722000111 on 25/11/26 at 12:00 PM. New M-PESA balance is Kshs2,234.00.")
SHORT = ("QGH7ABCD14 Confirmed. Kshs250.00 sent to MARY 0700111222 on 25/11/26 "
         "at 1:00 PM. New M-PESA balance is Kshs984.00.")


def _build_db(path: Path, rows, service: str = "SMS") -> None:
    """rows: (rowid, sender, text, is_from_me, date, attributedBody)."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
        CREATE TABLE message (rowid INTEGER PRIMARY KEY, text TEXT,
            attributedBody BLOB, handle_id INTEGER, is_from_me INTEGER, date INTEGER,
            service TEXT);
        """
    )
    handles: dict[str, int] = {}
    for rowid, sender, text, is_from_me, date, attributed in rows:
        if sender not in handles:
            hid = len(handles) + 1
            handles[sender] = hid
            con.execute("INSERT INTO handle (ROWID, id) VALUES (?, ?)", (hid, sender))
        con.execute(
            "INSERT INTO message (rowid, text, attributedBody, handle_id, is_from_me, date, service) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (rowid, text, attributed, handles[sender], is_from_me, date, service),
        )
    con.commit()
    con.close()


def _typedstream(body: str) -> bytes:
    """A minimal typedstream whose NSString is length-prefixed (< 128 bytes)."""
    data = body.encode("utf-8")
    assert len(data) < 128
    return b"\x04\x0bstreamtyped\x81\xe8\x03" + mpesa_messages._STRING_MARKERS[0] \
        + bytes([len(data)]) + data + b"\x86\x84"


@pytest.fixture
def wired(tmp_path, monkeypatch):
    """Point the reader and the store at throwaway paths."""
    db = tmp_path / "chat.db"
    monkeypatch.setenv("FREEDA_MESSAGES_DB", str(db))
    monkeypatch.setenv("FREEDA_MPESA_MESSAGES_CURSOR", str(tmp_path / "cursor.json"))
    monkeypatch.setattr(mpesa_store, "DB_PATH", tmp_path / "mpesa.sqlite3")
    monkeypatch.setattr(mpesa_balances, "DB_PATH", tmp_path / "mpesa.sqlite3")
    return db


def test_apple_epoch_conversion():
    t = 1_795_600_000_000  # ms since 1970
    assert mpesa_messages._apple_ms((t - mpesa_messages._APPLE_EPOCH_MS) * 1_000_000) == t
    assert mpesa_messages._apple_ms(t - mpesa_messages._APPLE_EPOCH_MS) == t
    assert mpesa_messages._apple_ms((t - mpesa_messages._APPLE_EPOCH_MS) // 1000) == t
    assert mpesa_messages._apple_ms(0) is None
    assert mpesa_messages._apple_ms(None) is None


def test_enabled_flag_defaults_off(monkeypatch):
    monkeypatch.delenv("FREEDA_MPESA_MESSAGES", raising=False)
    assert mpesa_messages.enabled() is False
    for value in ("1", "true", "YES", "on"):
        monkeypatch.setenv("FREEDA_MPESA_MESSAGES", value)
        assert mpesa_messages.enabled() is True


def test_sync_ingests_only_matching_messages(wired):
    ns = 1_795_600_000 * 10**9
    _build_db(wired, [
        (1, "MPESA", SENT, 0, ns, None),
        (2, "MPESA", RECEIVED, 0, ns, None),
        (3, "+254700111222", "Happy birthday!", 0, ns, None),   # wrong sender
        (4, "MPESA", "Confirmed. Kshs500.00 sent to X 0712000000", 1, ns, None),  # outgoing
    ])
    out = mpesa_messages.sync()
    assert out["ok"] is True
    assert out["scanned"] == 4
    assert out["matched"] == 2
    assert out["accepted"] == 2
    rows = mpesa_store.query(limit=10)
    assert len(rows) == 2
    assert {r["type"] for r in rows} == {"sent_or_paid", "received"}
    assert mpesa_store.stats()["count"] == 2


def test_second_sync_does_nothing(wired):
    ns = 1_795_600_000 * 10**9
    _build_db(wired, [(1, "MPESA", SENT, 0, ns, None)])
    first = mpesa_messages.sync()
    assert first["accepted"] == 1
    second = mpesa_messages.sync()
    assert second["scanned"] == 0
    assert second["accepted"] == 0
    assert second["cursor"] == first["cursor"]
    assert mpesa_store.stats()["count"] == 1


def test_attributed_body_is_decoded(wired):
    ns = 1_795_600_000 * 10**9
    _build_db(wired, [(1, "MPESA", None, 0, ns, _typedstream(SHORT))])
    out = mpesa_messages.sync()
    assert out["matched"] == 1 and out["accepted"] == 1
    row = mpesa_store.query(limit=1)[0]
    assert row["amount"] == "250.00"


def test_attributed_fallback_keeps_the_printable_text():
    # An unrecognised layout still yields the words the parser needs.
    blob = b"\x00\x01junk" + SHORT.encode() + b"\x00"
    text = mpesa_messages.decode_attributed(blob)
    assert "M-PESA" in text and "Kshs250.00" in text
    assert mpesa_messages.decode_attributed(None) == ""


def test_missing_database_is_not_an_error(wired):
    # No fixture file written: the reader reports honestly and does not raise.
    out = mpesa_messages.sync()
    assert out["ok"] is False
    assert out["accepted"] == 0
    assert mpesa_store.stats()["count"] == 0


def test_tool_syncs_only_when_enabled(wired, monkeypatch):
    import asyncio

    from freeda_app.integrations import mpesa_tool

    calls: list[int] = []
    monkeypatch.setattr(
        mpesa_messages, "sync",
        lambda *a, **k: (calls.append(1), {"ok": True, "accepted": 3, "duplicates": 1})[1])
    tool = mpesa_tool.MpesaTransactionsTool()

    monkeypatch.delenv("FREEDA_MPESA_MESSAGES", raising=False)
    out = asyncio.run(tool.execute("id", {"action": "summary"}))
    assert calls == []                                   # flag off: unchanged path
    assert "Messages sync" not in out.content[0]["text"]

    monkeypatch.setenv("FREEDA_MPESA_MESSAGES", "1")
    out = asyncio.run(tool.execute("id", {"action": "summary"}))
    assert calls == [1]
    assert "3 new" in out.content[0]["text"]

    out = asyncio.run(tool.execute("id", {"action": "sync"}))
    assert "3 new" in out.content[0]["text"]


def test_sync_reports_new_references(wired):
    ns = 1_795_600_000 * 10**9
    _build_db(wired, [(1, "MPESA", RECEIVED, 0, ns, None)])
    first = mpesa_messages.sync()
    assert first["accepted"] == 1
    assert first["new_references"] == [mpesa_store.query(limit=1)[0]["reference"]]
    second = mpesa_messages.sync()
    assert second["accepted"] == 0 and second["new_references"] == []


def test_shortcode_sender_is_accepted(wired):
    # On a Mac the M-PESA sender is a short code, not the "MPESA" name the
    # iPhone shows. The SMS service tag, not the sender name, is the signal.
    ns = 1_795_600_000 * 10**9
    _build_db(wired, [(1, "22006", SENT, 0, ns, None)])
    out = mpesa_messages.sync()
    assert out["matched"] == 1 and out["accepted"] == 1
    assert mpesa_store.stats()["count"] == 1


def test_imessage_lookalike_is_skipped(wired):
    # An iMessage that merely talks about M-PESA must not be ingested.
    ns = 1_795_600_000 * 10**9
    lookalike = "Paid you Kshs500.00 by M-PESA, ref QGH7ABCD12, see you soon"
    _build_db(wired, [(1, "+254700111222", lookalike, 0, ns, None)], service="iMessage")
    out = mpesa_messages.sync()
    assert out["matched"] == 0
    assert mpesa_store.stats()["count"] == 0


def test_balance_only_message_is_recorded(wired):
    # An M-Shwari balance note has no transaction and no "M-PESA" word.
    ns = 1_795_600_000 * 10**9
    mshwari = ("UKP2530DOO Confirmed . Your M-Shwari Deposit Account balance is "
               "Ksh0.40 .Transaction cost Ksh 0.00.")
    _build_db(wired, [(1, "MPESA", mshwari, 0, ns, None)])
    out = mpesa_messages.sync()
    assert out["accepted"] == 0
    assert out["balances"] == 1
    latest = {b["account"]: b["balance"] for b in mpesa_balances.latest()}
    assert latest["M-Shwari Deposit"] == "0.40"


def test_same_reference_counts_once(wired):
    # Safaricom and KCB report the same event with one shared M-PESA reference.
    ns = 1_795_600_000 * 10**9
    safaricom = ("UKP2530DLM Confirmed. You have received Ksh650.00 from KCB 1 501901 "
                 "on 25/11/26 at 9:49 PM New M-PESA balance is Ksh653.74.")
    kcb = ("You have received KES 650.0 from FRED OCHIENG. M-PESA Ref UKP2530DLM. "
           "Transaction Ref No DKP4HQY0E8")
    _build_db(wired, [(1, "MPESA", safaricom, 0, ns, None),
                      (2, "KCB", kcb, 0, ns, None)])
    out = mpesa_messages.sync()
    assert out["accepted"] == 1
    assert out["duplicates"] == 1
    assert mpesa_store.stats()["count"] == 1
