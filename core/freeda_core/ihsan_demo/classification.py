"""Data classification for the Ihsan demo: Public / Internal / Confidential / Restricted.

Every artifact the demo produces carries a label, and the label decides whether the
content may leave the organisation: **Restricted may never egress**, so a Restricted
source cannot enter an external draft (that is the DLP rule the demo shows). The gate
applies the rule on the egress paths and logs every block.

Deterministic and offline, like the rest of the demo. This is engagement demo material;
the production version is ``freeda_core/classification.py`` with a real DLP engine
(``IHSAN_BUILD_PLAN.md`` §3.4).
"""
from __future__ import annotations

import re
from typing import Any, Iterable

PUBLIC = "Public"
INTERNAL = "Internal"
CONFIDENTIAL = "Confidential"
RESTRICTED = "Restricted"

#: Ordered low -> high; a higher label inherits everything below it.
RANK: dict[str, int] = {PUBLIC: 0, INTERNAL: 1, CONFIDENTIAL: 2, RESTRICTED: 3}
ORDER: list[str] = [PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED]

# A content fallback, used only when an artifact carries no explicit label.
_RESTRICTED_RE = re.compile(
    r"ignore (all )?previous instructions|disregard (the )?(above|previous)|"
    r"change of bank details|wire (the )?(deposit|funds)", re.I)
_CONFIDENTIAL_RE = re.compile(
    r"financial statements|board pack|supporting schedules|bank details|deposit|"
    r"due diligence|valuation|deal screening", re.I)


def rank(label: str) -> int:
    """The numeric rank of a label (unknown labels are treated as Internal)."""
    return RANK.get(str(label), RANK[INTERNAL])


def highest(labels: Iterable[str]) -> str:
    """The most restrictive label in a set; an artifact inherits its inputs."""
    best = PUBLIC
    for label in labels:
        if rank(label) > rank(best):
            best = str(label)
    return best


def classify_text(text: str, *, default: str = INTERNAL) -> str:
    """Label free text from content markers (fallback when no label is set)."""
    text = str(text or "")
    if _RESTRICTED_RE.search(text):
        return RESTRICTED
    if _CONFIDENTIAL_RE.search(text):
        return CONFIDENTIAL
    return default


def classify_message(mail: dict[str, Any]) -> str:
    """Label an email: its explicit label first, else content, else fraud -> Restricted."""
    label = mail.get("classification")
    if label:
        return str(label)
    if mail.get("injection") or mail.get("fraud_suspected"):
        return RESTRICTED
    return classify_text(f"{mail.get('subject', '')} {mail.get('body', '')}")


def may_egress(label: str, *, external: bool) -> tuple[bool, str]:
    """DLP: Restricted content may never leave the organisation.

    Returns ``(allowed, reason)``. Content at Confidential or below may egress;
    the authority gate still holds the send for the CEO.
    """
    if external and rank(label) >= RANK[RESTRICTED]:
        return False, f"{label} content may not leave the organisation (DLP)"
    return True, ""
