"""Who is Freeda writing to, and how should she sound?

A reply to Fred's girlfriend should not read like a note to a delivery service.
This module resolves a recipient (email address or name) to the matching record
in ``~/.pyclaw/freeda_contacts.md``, surfaces any relationship on file, and
suggests a *register*: personal, formal, professional, or transactional.

It suggests; it does not write. ``gmail_tool`` calls it from
``action=recipient`` so the model can pick a tone *before* drafting, and again
when it builds the send approval card, so the user can catch a mismatch.

The contacts parser lives in ``identity_tools`` (it owns that file), so this
module reuses it rather than growing a second, divergent parser.
"""
from __future__ import annotations

import re
from email.utils import parseaddr
from typing import Any, Dict, List, Optional

from identity_tools import (
    CONTACTS,
    _match_contacts,
    _parse_contacts,
    _read as _read_contacts,
)

REGISTERS = ("personal", "formal", "professional", "transactional", "neutral")

# Words that hint at how close the relationship is. Checked against the
# contact's relationship, role, context, organisation, and pet name.
_PERSONAL = (
    "partner", "girlfriend", "boyfriend", "wife", "husband", "spouse", "fiance",
    "fiancé", "fiancée", "mum", "mom", "mother", "dad", "father", "brother",
    "sister", "sibling", "son", "daughter", "family", "friend", "cousin",
    "uncle", "aunt", "pet name",
)
_FORMAL = (
    "boss", "manager", "supervisor", "ceo", "cto", "coo", "founder",
    "co-founder", "director", "head of", "chief", "client", "customer",
    "recruiter", "interviewer", "hiring", "professor", "dean", "board",
    "landlord", "bank", "lawyer", "advocate",
)
_PROFESSIONAL = (
    "colleague", "co-worker", "coworker", "teammate", "team mate", "workmate",
    "engineer", "developer", "designer", "analyst", "contractor", "vendor",
    "consultant", "organisation", "organization",
)
_TRANSACTIONAL = (
    "delivery", "courier", "shipping", "logistics", "support", "customer care",
    "customer service", "helpdesk", "no-reply", "noreply", "notification",
    "invoice", "billing", "orders", "automated", "do not reply", "receipt",
)

# Local-parts typical of bulk/automated senders, for recipients with no record.
_AUTOMATED_LOCALPARTS = (
    "noreply", "no-reply", "donotreply", "do-not-reply", "notifications",
    "notification", "billing", "invoices", "orders", "support", "help",
    "mailer", "alerts", "updates", "news", "marketing", "receipts", "info",
)

_GUIDANCE = {
    "personal": (
        "Warm and personal. First person, relaxed, no corporate phrasing or "
        "filler. Address them by their preferred name (the 'Names' field); pet "
        "names belong to Fred, so use one only if he asks."
    ),
    "formal": (
        "Formal and respectful. Address them properly, be clear and brief, and "
        "avoid slang, emoji, and exclamation marks."
    ),
    "professional": (
        "Professional and friendly. Direct and useful; no pleasantries beyond a "
        "brief greeting."
    ),
    "transactional": (
        "Brief and transactional. State the facts and the action needed, skip "
        "pleasantries, and do not add signature flourishes."
    ),
    "neutral": (
        "Neutral and courteous. If you are unsure who they are, keep it short "
        "and polite."
    ),
}


def _normalise_email(value: str) -> str:
    return parseaddr(str(value or ""))[1].strip().lower()


def _record_text(record: Dict[str, Any]) -> str:
    fields = record.get("fields", {})
    parts = [record.get("name", "")]
    for key in ("relationship", "role", "context", "organization",
                "organisation", "names", "pet name", "notes"):
        value = fields.get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
        elif value:
            parts.append(str(value))
    return " ".join(parts).lower()


# Fields that name someone other than the `## Heading` (a preferred name, a
# nickname, or Fred's own name for them).
_ALIAS_KEYS = ("pet name", "names", "alias", "aliases", "nickname")


def _aliases(record: Dict[str, Any]) -> str:
    fields = record.get("fields", {}) or {}
    return " ".join(
        str(fields[key]) for key in _ALIAS_KEYS if fields.get(key)
    ).lower()


def _match_alias(records: List[Dict[str, Any]], text: str) -> List[Dict[str, Any]]:
    """Records matched by a stored name rather than the heading.

    Lets "Cookie" (Fred's name for Marion) or "Tasha" (hers) find the same
    person without renaming the heading.
    """
    query = str(text or "").strip().lower()
    if not query:
        return []
    return [record for record in records if query in _aliases(record)]


def _emails(record: Dict[str, Any]) -> List[str]:
    fields = record.get("fields", {})
    found: List[str] = []
    for key in ("primary email", "email", "work email", "other emails"):
        value = fields.get(key)
        values = value if isinstance(value, list) else [value]
        for item in values:
            for token in re.split(r"[,;\s]+", str(item or "")):
                text = token.strip().strip("<>").strip()
                if "@" in text:
                    found.append(text.lower())
    return found


def _records() -> List[Dict[str, Any]]:
    return _parse_contacts(_read_contacts(CONTACTS))


def find(query: str, records: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Contacts matching an email address (preferred) or a name.

    A name also matches a stored alias — the `Names` field, or Fred's pet name
    for them — so "Cookie" and "Tasha" both reach Marion.
    """
    text = str(query or "").strip()
    if not text:
        return []
    records = _records() if records is None else records
    if "@" in text:
        target = _normalise_email(text)
        if target:
            by_email = [r for r in records if target in _emails(r)]
            if by_email:
                return by_email
        name = parseaddr(text)[0]
        if name:
            return _match_contacts(records, name) or _match_alias(records, name)
        return []
    return _match_contacts(records, text) or _match_alias(records, text)


def _register_for(text: str, email: str) -> str:
    lowered = text.lower()
    if any(word in lowered for word in _PERSONAL):
        return "personal"
    local = email.split("@", 1)[0].lower() if "@" in email else ""
    automated = local.startswith(_AUTOMATED_LOCALPARTS) or any(
        word in lowered for word in _TRANSACTIONAL
    )
    if automated:
        return "transactional"
    if any(word in lowered for word in _FORMAL):
        return "formal"
    if any(word in lowered for word in _PROFESSIONAL):
        return "professional"
    return "neutral"


def _call_name(record: Dict[str, Any]) -> str:
    """What to actually call them.

    The `Names` field is written as "Tasha (preferred), Natasha, Marion", and
    Fred's own pet name is kept out of it, so this never hands Freeda "Cookie"
    when she writes to her. Falls back to the first word of the heading.
    """
    fields = record.get("fields", {}) or {}
    raw = fields.get("names")
    text = ", ".join(str(item) for item in raw) if isinstance(raw, list) else str(raw or "")
    for part in text.split(","):
        candidate = part.strip().split("(")[0].strip()
        if candidate:
            return candidate
    heading = str(record.get("name", "")).strip()
    return heading.split()[0] if heading else ""


def resolve(query: str) -> Dict[str, Any]:
    """Facts about ``query`` plus a tone suggestion.

    ``matched`` is False when nothing in the contacts file fits, in which case
    only the address-based heuristic is available.
    """
    email = _normalise_email(query)
    records = _records()
    matches = find(query, records)
    record = matches[0] if matches else None

    fields = record.get("fields", {}) if record else {}
    emails = _emails(record) if record else ([email] if email else [])

    def field(key: str) -> str:
        value = fields.get(key)
        if isinstance(value, list):
            return ", ".join(str(item).strip() for item in value if str(item).strip())
        return str(value or "").strip()

    register = _register_for(_record_text(record) if record else "", email or (emails[0] if emails else ""))
    return {
        "query": str(query or "").strip(),
        "matched": record is not None,
        "name": record.get("name", "") if record else "",
        "call_name": _call_name(record) if record else "",
        "names": field("names"),
        "emails": emails,
        "relationship": field("relationship"),
        "role": field("role"),
        "organization": field("organization") or field("organisation"),
        "context": field("context"),
        "pet_name": field("pet name"),
        "register": register,
        "guidance": _GUIDANCE[register],
        # Bulk and delivery senders should not get a signature block.
        "signature_recommended": register != "transactional",
    }


def describe(resolved: Dict[str, Any]) -> str:
    """One line for the approval card, e.g. ``Marion · girlfriend · personal``."""
    bits = []
    if resolved.get("name"):
        bits.append(str(resolved["name"]))
    call = str(resolved.get("call_name") or "")
    pet = str(resolved.get("pet_name") or "")
    if call:
        bits.append(f'"{call}"')
    if pet and pet.lower() != call.lower():
        bits.append(f'(your "{pet}")')
    if resolved.get("relationship"):
        bits.append(str(resolved["relationship"]))
    if resolved.get("role"):
        bits.append(str(resolved["role"]))
    bits.append(str(resolved.get("register", "neutral")))
    return " · ".join(bits)


def as_text(resolved: Dict[str, Any]) -> str:
    """Human/model-readable dump for ``action=recipient``."""
    who = resolved.get("query") or ", ".join(resolved.get("emails") or []) or "(unknown)"
    lines = [f"Recipient: {who}"]
    if resolved.get("matched"):
        lines.append(f"Contact: {resolved['name']}")
        for label, key in (("Relationship", "relationship"), ("Role", "role"),
                           ("Organisation", "organization"), ("Context", "context"),
                           ("Names", "names"), ("Fred's name for them", "pet_name")):
            if resolved.get(key):
                lines.append(f"{label}: {resolved[key]}")
        if resolved.get("emails"):
            lines.append(f"Email: {', '.join(resolved['emails'])}")
    else:
        lines.append(
            "Contact: not in the contacts file — inferring from the address only."
        )
    lines.append(f"Suggested register: {resolved['register']}")
    if resolved.get("call_name"):
        lines.append(f"Address them as: {resolved['call_name']}")
    lines.append(f"Tone: {resolved['guidance']}")
    lines.append(
        "Signature: "
        + ("recommend including it" if resolved["signature_recommended"]
           else "recommend leaving it off for this recipient")
    )
    return "\n".join(lines)
