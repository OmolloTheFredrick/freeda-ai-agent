"""Fundraising document rules — the NDA gate and the refresh rule.

The IA design's Fundraising documents page gives the base rules verbatim:
donor and investor models are built from the internal model; the agent flags
any figure that no longer matches; anything older than six months is marked
Refresh due; and an NDA is needed before the investor model may be sent.

The Developer Build List is newer and wins by its own rule ("where this list
and an earlier document differ, this list is newer and wins"). It widens both
rules: "An NDA is signed before any model or data room goes to an investor"
— the gate covers the data room, not only the model — and "anything older
than six months, or out of date after new actual figures, is marked Refresh
due" — staleness, not only age, triggers the refresh. Both extensions are
implemented here; the design page's wording is kept where they agree.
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


def may_open_data_room(nda_signed: bool) -> dict:
    """The same gate around the data room, in the build list's words: an
    NDA is signed before any model or data room goes to an investor."""
    if not nda_signed:
        return {"may_open": False, "reason": "NDA needed before opening",
                "rule": "an NDA is signed before any model or data room goes to an investor"}
    return {"may_open": True, "reason": ""}


def refresh_due(doc: FundraisingDocument, today: date, actuals_asof: date | None = None) -> bool:
    """Anything older than six months, or out of date after new actual
    figures, is marked Refresh due. The document's updated date stands for
    when its figures were current; actuals published after it stale it."""
    if doc.updated is None:
        return True
    if actuals_asof is not None and doc.updated < actuals_asof:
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
