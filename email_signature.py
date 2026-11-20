"""Freeda's email signature, appended to every message she sends.

Anyone who receives mail from Freeda should see at a glance that it came from
her, not from Fred directly. Both sending tools use this module so the wording
stays in one place: ``gmail_tool.py`` (Gmail) and ``email_tool.py`` (Brevo).

Override the whole signature with ``FREEDA_EMAIL_SIGNATURE`` (write ``\\n`` for
line breaks). Otherwise the default follows the identity file's ``Name:`` line
(``~/.pyclaw/freeda_identity.md``), falling back to ``FREEDA_OWNER_NAME`` and
then to a name-less form.

The signature is only appended once: re-signing a body that already ends with
it is a no-op, so drafting a reply to her own message does not stack it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

IDENTITY = Path.home() / ".pyclaw" / "freeda_identity.md"
_NAME_RE = re.compile(r"^\s*-\s*Name:\s*(.+?)\s*$", re.MULTILINE)

# A phrase kept verbatim so a body can be recognised as already signed.
MARKER = "Freeda · AI assistant"

SIGNATURE_ENV = "FREEDA_EMAIL_SIGNATURE"
OWNER_ENV = "FREEDA_OWNER_NAME"


def owner_name() -> Optional[str]:
    """The mailbox owner's name: env override, then the identity file."""
    override = (os.environ.get(OWNER_ENV) or "").strip()
    if override:
        return override
    try:
        match = _NAME_RE.search(IDENTITY.read_text())
    except OSError:
        return None
    return match.group(1).strip() if match else None


def signature_text() -> str:
    """The plain-text signature, including the ``--`` separator line."""
    override = os.environ.get(SIGNATURE_ENV)
    if override and override.strip():
        return override.replace("\\n", "\n").strip("\n")

    name = owner_name()
    heading = f"{MARKER} for {name}" if name else MARKER
    return f"--\n{heading}"


def _already_signed(body: str) -> bool:
    return MARKER in body


def text_body(body: str) -> str:
    """``body`` with the signature appended, once."""
    body = (body or "").rstrip()
    if _already_signed(body):
        return body
    return f"{body}\n\n{signature_text()}" if body else signature_text()


def html_body(body: str) -> str:
    """Signed body for an HTML-aware sender (Brevo).

    An HTML body is left as-is with the signature appended in a muted block;
    anything else is treated as plain text and wrapped, keeping its line breaks.
    """
    from html import escape

    body = (body or "").strip()
    if _already_signed(body):
        return body
    lines = "<br>".join(escape(part) for part in signature_text().splitlines())
    block = f'<p style="color:#666">{lines}</p>'
    if re.search(r"<\w+[^>]*>", body):  # looks like HTML already
        return f"{body}\n{block}"
    if not body:
        return block
    text = "<br>".join(escape(part) for part in body.splitlines())
    return f"<p>{text}</p>\n{block}"
