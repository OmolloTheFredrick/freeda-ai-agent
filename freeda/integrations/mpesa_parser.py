"""Local parser for common Safaricom M-PESA confirmation SMS formats.

Raw SMS is accepted only by the local phone gateway and is never sent to an
external parser or search provider.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

_REF = re.compile(r"\b(?=[A-Z0-9]{8,12}\b)(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)([A-Z0-9]{8,12})\b", re.I)
_AMOUNT = re.compile(r"(?:Kshs?|KES)\s*([\d,]+(?:\.\d{1,2})?)", re.I)
_BALANCE = re.compile(r"(?:balance\s+was|new\s+M-?PESA\s+balance\s+is|balance\s+is)\s*(?:Kshs?|KES)?\s*([\d,]+(?:\.\d{1,2})?)", re.I)
_PHONE = re.compile(r"\b(\+?\d[\d -]{7,14}\d)\b")
_DATE_TIME = re.compile(r"\bon\s+(\d{1,2}/\d{1,2}/\d{2,4})\s+at\s+(\d{1,2}:\d{2}\s*(?:[AP]M)?)", re.I)
_NAME_PATTERNS = (
    re.compile(r"\b(?:sent|send)\s+to\s+(.+?)\s+(?:\d{10,}|\d{7,})\b", re.I),
    re.compile(r"\bfrom\s+(.+?)\s+(?:\d{10,}|\d{7,})\b", re.I),
    re.compile(r"\bto\s+(.+?)\s+\d{6,}\b", re.I),
)


def _amount(match: re.Match[str] | None) -> str | None:
    if not match:
        return None
    try:
        return str(Decimal(match.group(1).replace(",", "")).quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def dedupe_key(reference: str) -> str:
    """Stable key for one transaction: its M-PESA reference.

    A reference is unique per transaction, but the *same* event can arrive as two
    SMS (for example a Safaricom confirmation and a KCB notice that both quote
    the same M-PESA reference). Keying on the reference alone makes the second
    one a duplicate, which the old reference+text key did not.
    """
    return hashlib.sha256(("ref:" + str(reference or "")).encode("utf-8")).hexdigest()


def parse_mpesa_sms(sender: str, body: str, received_at_ms: int | None = None) -> dict[str, Any] | None:
    """Parse a likely Safaricom transaction, returning None for other SMS."""
    text = " ".join(str(body or "").split())
    if not text or not re.search(r"\b(?:M-?PESA|MPESA)\b", text, re.I):
        return None

    ref_match = _REF.search(text)
    amount_match = _AMOUNT.search(text)
    if not ref_match or not amount_match:
        return None

    lowered = text.lower()
    if any(word in lowered for word in ("received", "you have received", "credited to")):
        txn_type = "received"
    elif any(word in lowered for word in ("sent to", "you sent", "paid to", "payment of")):
        txn_type = "sent_or_paid"
    elif any(word in lowered for word in ("withdraw", "withdrawn")):
        txn_type = "withdrawal"
    elif any(word in lowered for word in ("bought", "purchase", "airtime")):
        txn_type = "purchase"
    else:
        txn_type = "other"

    dt_match = _DATE_TIME.search(text)
    transaction_time = None
    if dt_match:
        for fmt in ("%d/%m/%Y %I:%M %p", "%d/%m/%y %I:%M %p", "%d/%m/%Y %H:%M", "%d/%m/%y %H:%M"):
            try:
                transaction_time = datetime.strptime(" ".join(dt_match.groups()).upper(), fmt).isoformat()
                break
            except ValueError:
                continue

    counterparty = None
    for pattern in _NAME_PATTERNS:
        name_match = pattern.search(text)
        if name_match:
            counterparty = name_match.group(1).strip(" .,;:")[:120]
            break
    phone_match = _PHONE.search(text)
    return {
        "reference": ref_match.group(1),
        "type": txn_type,
        "amount": _amount(amount_match),
        "balance": _amount(_BALANCE.search(text)),
        "counterparty": counterparty,
        "phone": re.sub(r"[ -]", "", phone_match.group(1)) if phone_match else None,
        "transaction_time": transaction_time,
        "received_at": datetime.fromtimestamp((received_at_ms or int(datetime.now().timestamp() * 1000)) / 1000, timezone.utc).isoformat(),
        "sender": str(sender or "")[:40],
        "dedupe_key": dedupe_key(ref_match.group(1)),
    }
