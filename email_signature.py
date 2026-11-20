"""Freeda's email signatures, appended to every message she sends.

Anyone who receives mail from Freeda should see at a glance that it came from
her, not from Fred directly. Both sending tools use this module so the wording
stays in one place: ``gmail_tool.py`` (Gmail) and ``brevo_client.py`` (Brevo,
via ``email_tool``).

There are two signature *identities*:

  * ``"freeda"`` (default) — Freeda signs as herself. This is **register
    aware**: a close, personal contact (the register ``email_recipients``
    reports for a partner or family) gets a warmer, more intimate sign-off,
    while everyone else gets the neutral one.
  * ``"fred"`` — Fred's own professional signature, built from his **contacts
    file** (``~/.pyclaw/freeda_contacts.md``, his own record), with the
    identity file's ``# Contact`` block (``~/.pyclaw/freeda_identity.md``) as
    the fallback for anything the directory does not hold. The contacts file is
    the live directory that new people get added to, so it is the primary
    source; ``# Contact`` supplies what it lacks (today, ``Title``).

``"none"`` leaves the body unsigned.

Override with environment variables:

  * ``FREEDA_EMAIL_SIGNATURE``           — Freeda's non-personal wording
  * ``FREEDA_EMAIL_SIGNATURE_PERSONAL``  — override the warm personal sign-off
  * ``FREEDA_EMAIL_SIGNATURE_FRED``      — override Fred's professional block
  * ``FREEDA_OWNER_NAME``                — the name in the neutral default

Write ``\\n`` for line breaks. The neutral default follows the identity file's
``Name:`` line, falling back to a name-less form.

The signature is only appended once. Every variant contains a marker, so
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
_BULLET_RE = re.compile(r"^\s*-\s*([^:]+):\s*(.*?)\s*$", re.MULTILINE)

# A phrase kept verbatim so a body can be recognised as already signed. Checked
# as a set because the active wording may come from the env, not this file.
MARKER = "Freeda · AI assistant"
_MARKERS = ("Freeda · AI assistant", "Freeda here", "--\nRegards,")

SIGNATURE_ENV = "FREEDA_EMAIL_SIGNATURE"
PERSONAL_SIGNATURE_ENV = "FREEDA_EMAIL_SIGNATURE_PERSONAL"
FRED_SIGNATURE_ENV = "FREEDA_EMAIL_SIGNATURE_FRED"
OWNER_ENV = "FREEDA_OWNER_NAME"

# Who is signing: Freeda, Fred himself, or nobody.
FREDA = "freeda"
FRED = "fred"
NONE = "none"
WHO = (FREDA, FRED, NONE)

# Card labels and result phrases for a signer choice, so both tools agree.
STYLE_LABELS = {
    FREDA: "Sign as Freeda",
    FRED: "Sign as Fred",
    NONE: "No signature",
}
_SIGNED_NOTES = {
    FREDA: "with my signature",
    FRED: "signed as Fred",
    NONE: "without a signature",
}
_CARD_NOTES = {
    FREDA: "My signature is included.",
    FRED: "Fred's signature is included.",
    NONE: "No signature.",
}


def signed_note(who: str) -> str:
    """How a send result should describe the signature."""
    return _SIGNED_NOTES.get((who or "").strip().lower(), _SIGNED_NOTES[NONE])


def card_note(who: str) -> str:
    """The signature note appended to an approval card's preview."""
    return _CARD_NOTES.get((who or "").strip().lower(), _CARD_NOTES[NONE])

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


def identity_values() -> dict:
    """``- Key: value`` bullets from the identity file, lowercased keys.

    First occurrence wins, so a dedicated ``# Contact`` block can sit beside
    the rest of the file without fighting the earlier prose.
    """
    try:
        text = IDENTITY.read_text()
    except OSError:
        return {}
    values: dict = {}
    for key, value in _BULLET_RE.findall(text):
        name = key.strip().lower()
        if name and name not in values:
            values[name] = value.strip()
    return values


def contact_values(who: str = "") -> dict:
    """One person's bullets from ``freeda_contacts.md``.

    With no name, Fred's own record (``Relationship: Self``) is returned. This
    reuses the contacts parser in ``identity_tools`` rather than growing a
    second one; the import is local so this module stays cheap to load.
    """
    try:
        from identity_tools import CONTACTS, _parse_contacts, _read  # noqa: PLC0415
        records = _parse_contacts(_read(CONTACTS))
    except Exception:  # noqa: BLE001 - a missing directory must not break a send
        return {}

    target = str(who or "").strip().lower()
    for record in records:
        fields = record.get("fields") or {}
        name = str(record.get("name", ""))
        if not target:
            if str(fields.get("relationship", "")).strip().lower() == "self":
                return {"name": name, **fields}
            continue
        haystack = " ".join([
            name, str(fields.get("names", "")), str(fields.get("pet name", "")),
            str(fields.get("alias", "")), str(fields.get("email", "")),
            str(fields.get("primary email", "")),
        ]).lower()
        if target in haystack:
            return {"name": name, **fields}
    return {}


def _as_text(value: object) -> str:
    """A contact field as one line: a list becomes a comma-separated string."""
    if isinstance(value, list):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    return str(value or "").strip()


def _pick(*candidates) -> str:
    """First ``(source, key)`` pair that holds a non-empty value."""
    for source, key in candidates:
        value = _as_text(source.get(key))
        if value:
            return value
    return ""


def _from_env(name: str) -> str:
    value = os.environ.get(name)
    return value.replace("\\n", "\n").strip("\n") if value and value.strip() else ""


def fred_signature_text() -> str:
    """Fred's professional signature, built from his contacts record.

    ``freeda_contacts.md`` (his own ``Relationship: Self`` entry) is the
    primary source, since that is the directory new people are added to; the
    identity file's ``# Contact`` block fills anything it lacks. Sections with
    nothing on file are omitted, so a missing website or mobile number never
    renders an empty label.
    """
    override = _from_env(FRED_SIGNATURE_ENV)
    if override:
        return override

    me = contact_values()
    fallback = identity_values()

    name = _pick((me, "name"), (fallback, "name")) or owner_name() or ""
    title = _pick(
        (me, "title"), (fallback, "title"), (me, "role"), (fallback, "role")
    )
    mobile = _pick((me, "mobile"), (me, "phone"), (fallback, "mobile"), (fallback, "phone"))
    alternate = _pick(
        (me, "alternate emails"), (me, "alternate email"), (me, "other emails"),
        (fallback, "alternate emails"), (fallback, "alternate email"),
    )
    links = [
        value for value in (
            _pick((me, "website"), (fallback, "website")),
            _pick((me, "linkedin"), (fallback, "linkedin")),
        ) if value
    ]

    lines = ["--", "Regards,"]
    if name:
        lines.append(f"{name},")
    if title:
        lines.append(f"{title},")
    if mobile:
        lines += ["Mobile:", mobile]
    if alternate:
        lines += ["Alternate Emails:", alternate]
    if links:
        lines += ["Websites:", *links]
    return "\n".join(lines)


def signature_text(register: str = "", who: str = FREDA) -> str:
    """The plain-text signature for a register and a signer.

    ``who="fred"`` returns Fred's professional block; ``"none"`` returns empty;
    otherwise Freeda signs, with the warm wording for a close register and the
    neutral wording (or ``FREEDA_EMAIL_SIGNATURE``) for everyone else.
    """
    who = (who or FREDA).strip().lower()
    if who == NONE:
        return ""
    if who == FRED:
        return fred_signature_text()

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


def style_from(args: dict) -> Optional[str]:
    """The signer a tool call asks for, or ``None`` to ask on the card.

    ``signature_style`` wins; the older boolean ``signature`` is accepted as
    shorthand (true = ``freeda``, false = ``none``), so existing callers keep
    working.
    """
    args = args or {}
    explicit = str(args.get("signature_style") or "").strip().lower()
    if explicit in WHO:
        return explicit
    signature = args.get("signature")
    if signature is None:
        return None
    return FREDA if signature else NONE


def text_body(body: str, register: str = "", who: str = FREDA) -> str:
    """``body`` with the signature appended, once (empty when ``who="none"``)."""
    body = (body or "").rstrip()
    if (who or FREDA).strip().lower() == NONE:
        return body
    if _already_signed(body):
        return body
    signature = signature_text(register, who)
    return f"{body}\n\n{signature}" if body else signature


def html_body(body: str, register: str = "", who: str = FREDA) -> str:
    """Signed body for an HTML-aware sender (Brevo).

    An HTML body is left as-is with the signature appended in a muted block;
    anything else is treated as plain text and wrapped, keeping its line breaks.
    """
    from html import escape

    body = (body or "").strip()
    if (who or FREDA).strip().lower() == NONE or _already_signed(body):
        return body
    lines = "<br>".join(escape(part) for part in signature_text(register, who).splitlines())
    block = f'<p style="color:#666">{lines}</p>'
    if re.search(r"<\w+[^>]*>", body):  # looks like HTML already
        return f"{body}\n{block}"
    if not body:
        return block
    text = "<br>".join(escape(part) for part in body.splitlines())
    return f"<p>{text}</p>\n{block}"
