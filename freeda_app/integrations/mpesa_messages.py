"""Read M-PESA SMS that reached this Mac through iPhone text forwarding.

iOS gives no app the SMS inbox, so the shipped Android forwarder cannot help on
an iPhone. The Messages app already receives the SMS, and with Text Message
Forwarding the Mac keeps a copy in ``~/Library/Messages/chat.db``. This module
reads that database **read-only**, copies matching transactions and account
balances into the same local stores the phone gateway writes
(:mod:`mpesa_store`, :mod:`mpesa_balances`), and remembers how far it has read so
a re-run does nothing.

Nothing leaves the machine, and the Messages database is never written.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from freeda_app.integrations import mpesa_balances
from freeda_app.integrations import mpesa_store
from freeda_core import paths

ENV_FLAG = "FREEDA_MPESA_MESSAGES"
ENV_DB = "FREEDA_MESSAGES_DB"
ENV_CURSOR = "FREEDA_MPESA_MESSAGES_CURSOR"
DEFAULT_DB = Path.home() / "Library" / "Messages" / "chat.db"

# Apple's Cocoa epoch is 2001-01-01 UTC; ``message.date`` counts from there.
_APPLE_EPOCH_MS = 978307200000

# M-PESA arrives as an SMS. On a Mac the sender may be a short code rather than
# the "MPESA" name the iPhone shows, so accept any SMS/MMS as a candidate and
# let the parsers decide — both the transaction parser and the balance parser.
_SENDER = re.compile(r"M-?PESA|SAFARICOM", re.I)
_SMS_SERVICES = frozenset({"SMS", "MMS"})
# Only used to sanity-check the typedstream decode below.
_ECOSYSTEM = re.compile(r"M-?PESA|M-?SHWARI|KCB|POCHI|ZIIDI|SAFARICOM", re.I)

# ``attributedBody`` keeps the string behind an NSString class marker.
_STRING_MARKERS = (b"\x01\x94\x84\x01\x2b", b"\x94\x84\x01\x2b")

_TRUE = frozenset({"1", "true", "yes", "on"})


def enabled() -> bool:
    """True when the Messages reader is turned on (``FREEDA_MPESA_MESSAGES``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def messages_db() -> Path:
    raw = os.environ.get(ENV_DB) or str(DEFAULT_DB)
    return Path(os.path.expanduser(raw))


def cursor_path() -> Path:
    override = os.environ.get(ENV_CURSOR)
    if override:
        return Path(os.path.expanduser(override))
    return paths.home() / "mpesa_messages.json"


def _connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def available() -> bool:
    """True when the Messages database exists and can be opened read-only.

    A missing file, or Full Disk Access not granted, both come back False — the
    caller treats that as "nothing to sync", never as an error.
    """
    path = messages_db()
    if not path.is_file():
        return False
    try:
        con = _connect(path)
    except sqlite3.Error:
        return False
    try:
        con.execute("SELECT rowid FROM message LIMIT 1").fetchone()
        return True
    except sqlite3.Error:
        return False
    finally:
        con.close()


def _apple_ms(value: Any) -> int | None:
    """Apple Cocoa time to ms since 1970, normalising s/ms/ns by magnitude."""
    try:
        ticks = int(value)
    except (TypeError, ValueError):
        return None
    if ticks <= 0:
        return None
    if ticks < 10**10:            # seconds since 2001  (< ~317 years)
        return ticks * 1000 + _APPLE_EPOCH_MS
    if ticks < 10**13:            # milliseconds since 2001
        return ticks + _APPLE_EPOCH_MS
    return ticks // 1_000_000 + _APPLE_EPOCH_MS   # nanoseconds since 2001


def _length_prefixed(blob: bytes, start: int) -> str:
    """Read a typedstream length-prefixed UTF-8 string at ``start``."""
    size = len(blob)
    if start >= size:
        return ""
    length = blob[start]
    pos = start + 1
    if length & 0x80:             # multi-byte length for longer strings
        if pos >= size:
            return ""
        length = ((length & 0x7F) << 8) | blob[pos]
        pos += 1
    if length <= 0 or pos + length > size:
        return ""
    return blob[pos:pos + length].decode("utf-8", "ignore")


def _printable(blob: bytes) -> str:
    text = blob.decode("utf-8", "ignore")
    return "".join(ch for ch in text if ch.isprintable() or ch == "\n")


def decode_attributed(blob: bytes | None) -> str:
    """Best-effort text out of a Messages ``attributedBody`` typedstream.

    Recent macOS stores the body as an NSAttributedString and leaves ``text``
    NULL. Try the length-prefixed string behind the NSString marker first; if
    that layout is not recognised, fall back to the printable bytes, which still
    carries the words the parser needs.
    """
    if not blob:
        return ""
    data = bytes(blob)
    for marker in _STRING_MARKERS:
        at = data.find(marker)
        if at == -1:
            continue
        text = _length_prefixed(data, at + len(marker))
        if text and _ECOSYSTEM.search(text):
            return text
    return _printable(data)


def _message_body(row: sqlite3.Row) -> str:
    text = str(row["text"] or "").strip()
    if text:
        return text
    return decode_attributed(row["attributed"]).strip()


def _read_cursor() -> int:
    try:
        data = json.loads(cursor_path().read_text(encoding="utf-8"))
        return int(data.get("rowid") or 0)
    except (OSError, ValueError, TypeError):
        return 0


def _write_cursor(rowid: int) -> None:
    paths.write_private(cursor_path(), json.dumps({"rowid": int(rowid)}))


def ingest_message(sender: str, body: str, received_at_ms: int | None = None,
                   is_from_me: bool = False) -> dict[str, Any]:
    """Feed one message through both parsers; return counts and the reference.

    Shared by this reader and the iOS backup reader (:mod:`mpesa_ios_backup`) so
    the two routes store exactly the same way: the transaction parser
    (:mod:`mpesa_store`) and the balance parser (:mod:`mpesa_balances`) each see
    the body and decide. ``matched`` counts a body either parser recognised;
    ``reference`` names the newly stored transaction ("" when none was stored).
    """
    if is_from_me or not body:
        return {"matched": 0, "accepted": 0, "duplicate": 0, "balances": 0,
                "reference": ""}
    result = mpesa_store.ingest(sender, body, received_at_ms)
    balance = mpesa_balances.ingest(sender, body, received_at_ms)
    duplicate = bool(result.get("accepted") and result.get("duplicate"))
    accepted = bool(result.get("accepted") and not duplicate)
    return {
        "matched": 1 if (result.get("accepted") or balance["matched"]) else 0,
        "accepted": 1 if accepted else 0,
        "duplicate": 1 if duplicate else 0,
        "balances": balance["stored"],
        "reference": str(result.get("reference") or "") if accepted else "",
    }


def sync(limit: int = 500) -> dict[str, Any]:
    """Copy new M-PESA messages into the local store; return counts only.

    ``limit`` caps how many new rows are read per call so one sync cannot run
    away on a large backlog. The cursor records the highest ``rowid`` seen, so
    the next call continues where this one stopped.
    """
    cursor = _read_cursor()
    if not available():
        return {"ok": False, "reason": "Messages database is not readable",
                "scanned": 0, "matched": 0, "accepted": 0, "duplicates": 0,
                "balances": 0, "cursor": cursor, "new_references": []}

    con = _connect(messages_db())
    try:
        rows = con.execute(
            """SELECT m.rowid AS rowid,
                      COALESCE(h.id, '') AS sender,
                      m.is_from_me AS is_from_me,
                      m.text AS text,
                      m.attributedBody AS attributed,
                      m.date AS date,
                      m.service AS service
                 FROM message m
                 LEFT JOIN handle h ON h.ROWID = m.handle_id
                WHERE m.rowid > ?
                ORDER BY m.rowid
                LIMIT ?""",
            (cursor, max(1, int(limit))),
        ).fetchall()
    finally:
        con.close()

    scanned = matched = accepted = duplicates = balances = 0
    new_references: list[str] = []
    highest = cursor
    for row in rows:
        highest = max(highest, int(row["rowid"]))
        scanned += 1
        if row["is_from_me"]:
            continue
        sender = str(row["sender"] or "")
        service = str(row["service"] or "").upper()
        if not _SENDER.search(sender) and service not in _SMS_SERVICES:
            continue
        body = _message_body(row)
        if not body:
            continue
        counts = ingest_message(sender, body, _apple_ms(row["date"]))
        matched += counts["matched"]
        accepted += counts["accepted"]
        duplicates += counts["duplicate"]
        balances += counts["balances"]
        if counts.get("reference"):
            new_references.append(str(counts["reference"]))

    if highest > cursor:
        _write_cursor(highest)
    return {"ok": True, "scanned": scanned, "matched": matched,
            "accepted": accepted, "duplicates": duplicates,
            "balances": balances, "cursor": highest,
            "new_references": new_references}
