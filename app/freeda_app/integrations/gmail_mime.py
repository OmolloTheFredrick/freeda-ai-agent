"""MIME parsing helpers for the Gmail tool.

Extracted from ``gmail_tool`` — header lookup, base64 decoding, the html
stripper, body extraction and the one-line brief. Pure functions over Gmail
API payloads; no client or store access.
"""
from __future__ import annotations

import base64
from html import unescape
import re
from typing import Optional

def _header(payload: dict, name: str) -> str:
    for row in payload.get("headers", []) or []:
        if str(row.get("name", "")).lower() == name.lower():
            return str(row.get("value", ""))
    return ""


def _decode(data: str) -> str:
    if not data:
        return ""
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (ValueError, base64.binascii.Error):
        return ""
    return raw.decode("utf-8", errors="replace")


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    text = re.sub(r"(?s)<br\s*/?>", "\n", text)
    text = re.sub(r"(?s)</p>", "\n\n", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _extract_body(payload: dict, prefer: str = "text/plain") -> str:
    """Best-effort plain text for a message payload."""
    plain, html = "", ""

    def walk(part: dict) -> None:
        nonlocal plain, html
        mime = str(part.get("mimeType", ""))
        data = (part.get("body") or {}).get("data")
        if mime == "text/plain" and data and not plain:
            plain = _decode(data)
        elif mime == "text/html" and data and not html:
            html = _strip_html(_decode(data))
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    if prefer == "text/html" and html:
        return html
    return plain or html


def _brief(message: dict, index: Optional[int] = None) -> str:
    payload = message.get("payload") or {}
    sender = _header(payload, "From") or "(unknown sender)"
    subject = _header(payload, "Subject") or "(no subject)"
    date = _header(payload, "Date")
    prefix = f"{index}. " if index is not None else ""
    line = f"{prefix}[{message.get('id', '?')}] {sender} — {subject}"
    if date:
        line += f" ({date})"
    snippet = message.get("snippet")
    if snippet:
        line += f"\n     {snippet[:160]}"
    return line

