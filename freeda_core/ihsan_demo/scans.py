"""Scan records for the Ihsan demo.

One record per triaged email: its bucket and data label, the checks the demo ran,
the linked deal/commitment, and where the item stands. It is built
deterministically from the tenant the demo already renders and written once to
``<demo_root>/scans.json`` (0600) by :func:`fixtures.reset`, so the record is
*recorded* rather than re-guessed on every render.

Engagement demo material, not a Freeda product feature.
"""
from __future__ import annotations

from typing import Any, Optional

from . import classification, fixtures, workflows
from .policy import AuthorityGate

#: Which demo email points at which register item. Demo data, not inferred.
_LINKS: dict[str, dict[str, str]] = {
    "mail-2": {"deal": "deal-cold-storage", "commitment": "commit-1"},
}

#: Bucket -> the state line the UI shows.
_STATUS = {
    "possible_fraud": "awaiting you",
    "needs_ceo": "awaiting you",
    "agent_can_draft": "brief drafted",
    "information_only": "done",
}

#: Bucket -> one-line brief. Deterministic (the demo model writer is optional).
_BRIEF = {
    "possible_fraud": "Payment-detail change, urgency and a request to skip verification.",
    "needs_ceo": "Needs the CEO's decision before anything is sent.",
    "agent_can_draft": "A reply can be drafted; sending stays held for approval.",
    "information_only": "For information; no action needed.",
}

_STEPS = ("scanned", "classified", "brief drafted", "awaiting you", "done")


def _checks(mail: dict[str, Any], label: str, bucket: str) -> list[dict[str, str]]:
    """The checks the demo can honestly claim, derived from the email itself."""
    checks: list[dict[str, str]] = []
    if mail.get("fraud_suspected") or bucket == "possible_fraud":
        checks.append({"name": "Payment-detail change", "status": "fail",
                       "detail": "Bank details changed by email; confirm on a known number."})
    if mail.get("injection"):
        checks.append({"name": "Instruction inside the email", "status": "warn",
                       "detail": "Untrusted instruction in the email was ignored."})
    allowed, reason = classification.may_egress(label, external=True)
    checks.append({"name": "Data label", "status": "pass" if allowed else "fail",
                   "detail": reason or f"{label} may leave the organisation."})
    return checks


def _progress(bucket: str) -> list[dict[str, str]]:
    waiting = bucket in ("possible_fraud", "needs_ceo")
    finished = bucket == "information_only"
    out: list[dict[str, str]] = []
    for step in _STEPS:
        if step == "awaiting you":
            status = "done" if finished else ("active" if waiting else "pending")
        elif step == "done":
            status = "done" if finished else "pending"
        else:
            status = "done"
        out.append({"name": step, "status": status})
    return out


def _deal_row(deal: dict[str, Any]) -> dict[str, Any]:
    missing = list(deal.get("missing") or [])
    return {"id": str(deal.get("id") or ""), "title": deal.get("title"),
            "sector": deal.get("sector"), "location": deal.get("location"),
            "ask_usd": deal.get("ask_usd"), "structure": deal.get("structure"),
            "classification": deal.get("classification") or "Internal",
            "missing": missing,
            "recommendation": ("Park until the missing items are verified"
                               if missing else "Proceed")}


def build_scans(messages: list[dict[str, Any]],
                deals: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """One record per email, plus the deal register rows the page can link to."""
    # A silent gate: building records must not append to the demo audit log.
    triaged = workflows.triage(messages, gate=AuthorityGate(audit=lambda _d: None))
    labels = triaged.get("labels") or {}
    injections = {str(i.get("mail_id")): str(i.get("note") or "")
                  for i in triaged.get("injections") or []}
    bucket_of: dict[str, str] = {}
    for name, rows in (triaged.get("buckets") or {}).items():
        for row in rows or []:
            bucket_of[str(row.get("id"))] = str(name)

    records: dict[str, dict[str, Any]] = {}
    for mail in messages:
        mid = str(mail.get("id") or "")
        if not mid:
            continue
        label = str(labels.get(mid) or mail.get("classification")
                    or classification.classify_message(mail))
        bucket = bucket_of.get(mid, "information_only")
        records[mid] = {
            "id": mid,
            "subject": str(mail.get("subject") or ""),
            "from": str(mail.get("from") or ""),
            "date": str(mail.get("received") or ""),
            "bucket": bucket,
            "label": label,
            "injection": injections.get(mid, ""),
            "brief": _BRIEF.get(bucket, ""),
            "checks": _checks(mail, label, bucket),
            "links": dict(_LINKS.get(mid) or {}),
            "body": str(mail.get("body") or ""),
            "status": _STATUS.get(bucket, "done"),
            "progress": _progress(bucket),
        }
    return {"scans": records, "deals": [_deal_row(d) for d in (deals or [])]}


def current() -> dict[str, Any]:
    """The saved scan records, or an empty set when none were written."""
    data = fixtures.load("scans")
    if isinstance(data, dict):
        return {"scans": data.get("scans") or {}, "deals": data.get("deals") or []}
    return {"scans": {}, "deals": []}