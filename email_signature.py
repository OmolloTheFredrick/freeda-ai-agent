"""Freeda's email signature, appended to every message she sends.

Anyone who receives mail from Freeda should see at a glance that it came from
her, not from Fred directly. Both sending tools use this module so the wording
stays in one place: ``gmail_tool.py`` (Gmail) and ``brevo_client.py`` (Brevo,
via ``email_tool``).

The signature is **register aware**. A note to a close, personal contact — the
girlfriend, family — signs off warmly and intimately; everyone else gets the
neutral sign-off. The register comes from ``email_recipients``.

Override with environment variables:

  * ``FREEDA_EMAIL_SIGNATURE``           — used for every register except personal
  * ``FREEDA_EMAIL_SIGNATURE_PERSONAL``  — overrides the warm personal sign-off
  * ``FREEDA_OWNER_NAME``                — the name in the neutral default

Write ``\\n`` for line breaks. The neutral default follows the identity file's
``Name:`` line (``~/.pyclaw/freeda_identity.md``), falling back to a name-less
form.

The signature is only appended once. Every variant contains a marker phrase, so
re-signing a body that already ends with *any* of them is a no-op — including
when the active wording comes from the environment rather than this file.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

IDENTITY = Path.home() / ".pyclaw" / "freeda_identity.md"
_NAME_RE = re.compile(r"^\s*-\s*Name:\s*(.+?)\s*$", re.MULTILINE)

# A phrase kept verbatim so a body can be recognised as already signed. Checked
# as a set because the active wording may come from the env, not this file.
MARKER = "Freeda · AI assistant"
_MARKERS = ("Freeda · AI assistant", "Freeda here")

SIGNATURE_ENV = "FREEDA_EMAIL_SIGNATURE"
PERSONAL_SIGNATURE_ENV = "FREEDA_EMAIL_SIGNATURE_PERSONAL"
OWNER_ENV = "FREEDA_OWNER_NAME"

# Registers that should get the warm, intimate sign-off.
CLOSE_REGISTERS = ("personal",)

# Warm sign-off for someone Freeda and Fred are both close to.
_PERSONAL_SIGNATURE = (
    "--\n"
    "🤖💛 Freeda here — Fred's AI assistant.\n"
    "You're his favourite, and honestly mine too.\n"
    "All my love,\n"
    "Freeda"
)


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


def _from_env(name: str) -> str:
    value = os.environ.get(name)
    return value.replace("\\n", "\n").strip("\n") if value and value.strip() else ""


def signature_text(register: str = "") -> str:
    """The plain-text signature for a register, including the ``--`` line.

    ``personal`` gets the warm sign-off (or ``FREEDA_EMAIL_SIGNATURE_PERSONAL``);
    every other register uses ``FREEDA_EMAIL_SIGNATURE`` when set, else the
    neutral default built from the owner's name.
    """
    if (register or "").strip().lower() in CLOSE_REGISTERS:
        return _from_env(PERSONAL_SIGNATURE_ENV) or _PERSONAL_SIGNATURE

    override = _from_env(SIGNATURE_ENV)
    if override:
        return override

    name = owner_name()
    heading = f"{MARKER} for {name}" if name else MARKER
    return f"--\n{heading}"


def _already_signed(body: str) -> bool:
    return any(marker in body for marker in _MARKERS)


def text_body(body: str, register: str = "") -> str:
    """``body`` with the register's signature appended, once."""
    body = (body or "").rstrip()
    if _already_signed(body):
        return body
    return f"{body}\n\n{signature_text(register)}" if body else signature_text(register)


def html_body(body: str, register: str = "") -> str:
    """Signed body for an HTML-aware sender (Brevo).

    An HTML body is left as-is with the signature appended in a muted block;
    anything else is treated as plain text and wrapped, keeping its line breaks.
    """
    from html import escape

    body = (body or "").strip()
    if _already_signed(body):
        return body
    lines = "<br>".join(escape(part) for part in signature_text(register).splitlines())
    block = f'<p style="color:#666">{lines}</p>'
    if re.search(r"<\w+[^>]*>", body):  # looks like HTML already
        return f"{body}\n{block}"
    if not body:
        return block
    text = "<br>".join(escape(part) for part in body.splitlines())
    return f"<p>{text}</p>\n{block}"
