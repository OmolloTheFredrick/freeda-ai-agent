"""Fundraising document rules — the NDA gate and the six-month refresh.

Verbatim from the IA design's Fundraising documents page: donor and investor
models are built from the internal model; the agent flags any figure that no
longer matches; anything older than six months is marked Refresh due; and an
NDA is needed before the investor model may be sent — the design shows the
investor model in red with exactly those words.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

REFRESH_AFTER_MONTHS = 6


class FundraisingRuleError(ValueError):
    pass


@dataclass
class FundraisingDocument:
    name: str
    audience: str                    # Everyone | Donors | Investors
    version: str = "v1"
    status: str = "draft"            # draft | approved | final
    updated: date | None = None
    nda_signed: bool = False


def may_send(doc: FundraisingDocument) -> dict:
    """The NDA gate: investor material never leaves without one. The answer
    is a decision record, not a bare boolean — the reason is the control."""
    if doc.audience == "Investors" and not doc.nda_signed:
        return {"may_send": False, "reason": "NDA needed before sending",
                "rule": "an investor model never leaves before the NDA is signed"}
    return {"may_send": True, "reason": ""}


def refresh_due(doc: FundraisingDocument, today: date) -> bool:
    """Anything older than six months is marked Refresh due."""
    if doc.updated is None:
        return True
    months = (today.year - doc.updated.year) * 12 + (today.month - doc.updated.month)
    if today.day < doc.updated.day:
        months -= 1
    return months >= REFRESH_AFTER_MONTHS


def document_status_line(doc: FundraisingDocument, today: date) -> str:
    """What the documents table shows — the rules surface, they don't hide."""
    if doc.audience == "Investors" and not doc.nda_signed and doc.status == "draft":
        return "NDA needed before sending"
    if refresh_due(doc, today):
        return "Refresh due"
    return {"draft": "Draft", "approved": "Approved", "final": "Final"}.get(doc.status, doc.status)
