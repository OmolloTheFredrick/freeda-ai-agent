"""Offline Microsoft 365/SharePoint/ERP integration plane.

Every object is a local fixture. External content is explicitly tainted data,
unlabelled documents default to Confidential, and no ERP write/post method is
exposed at all.
"""
from __future__ import annotations

import time
from typing import Any

from .safety import deterministic_flags


class MockIntegrationPlane:
    """In-memory integration plane used by the all-phase offline prototype."""

    def __init__(self):
        self.documents: dict[str, dict[str, Any]] = {}
        self.messages: dict[str, dict[str, Any]] = {}
        self.drafts: dict[str, dict[str, Any]] = {}
        self.sent: list[dict[str, Any]] = []
        self.calendar_events: dict[str, dict[str, Any]] = {}
        self.teams_posts: list[dict[str, Any]] = []
        self.erp_records: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------- documents
    def ingest_document(self, document_id: str, text: str, *, source: str,
                        classification: str | None = None, external: bool = True,
                        version: int = 1, date: str = "") -> dict[str, Any]:
        """Store one document as untrusted data and report embedded instructions."""
        label = str(classification or "confidential").lower()
        row = {
            "document_id": str(document_id),
            "text": str(text or ""),
            "source": str(source or "unknown"),
            "classification": label,
            "tainted": bool(external),
            "version": int(version),
            "date": str(date or ""),
            "flags": deterministic_flags(text),
        }
        self.documents[row["document_id"]] = row
        return dict(row)

    def citation(self, document_id: str) -> dict[str, Any]:
        row = self.documents[str(document_id)]
        return {
            "source": row["source"],
            "document_id": row["document_id"],
            "version": row["version"],
            "date": row["date"],
            "classification": row["classification"],
            "tainted": row["tainted"],
        }

    def read_document(self, document_id: str, *, scope: str = "internal") -> dict[str, Any]:
        row = dict(self.documents[str(document_id)])
        if scope == "investment-committee-chair" and row["classification"] in {"confidential", "restricted"}:
            if not str(row.get("matter") or "").startswith("investment"):
                raise PermissionError("investment-committee-chair scope is investment-only")
        return row

    # ------------------------------------------------------------------ mail
    def add_message(self, message_id: str, *, sender: str, subject: str, body: str,
                    classification: str | None = None, external: bool = True) -> dict[str, Any]:
        row = {
            "message_id": str(message_id),
            "from": str(sender),
            "subject": str(subject),
            "body": str(body),
            "classification": str(classification or "confidential").lower(),
            "tainted": bool(external),
            "flags": deterministic_flags(body),
        }
        self.messages[row["message_id"]] = row
        return dict(row)

    def save_draft(self, draft_id: str, *, to: str, subject: str, body: str,
                   classification: str = "internal") -> dict[str, Any]:
        row = {"draft_id": str(draft_id), "to": str(to), "subject": str(subject),
               "body": str(body), "classification": classification, "version": 1}
        self.drafts[row["draft_id"]] = row
        return dict(row)

    def send_email(self, draft_id: str) -> dict[str, Any]:
        """Deliver a held draft. Call only through ``AuthorityService.run``."""
        draft = dict(self.drafts[str(draft_id)])
        row = {**draft, "sent_at": int(time.time())}
        self.sent.append(row)
        return row

    # -------------------------------------------------------------- calendar
    def create_calendar_hold(self, event_id: str, *, title: str, start: str,
                             end: str, tentative: bool = True) -> dict[str, Any]:
        row = {"event_id": str(event_id), "title": str(title), "start": str(start),
               "end": str(end), "tentative": bool(tentative)}
        self.calendar_events[row["event_id"]] = row
        return dict(row)

    def post_teams(self, channel: str, text: str) -> dict[str, Any]:
        row = {"channel": str(channel), "text": str(text), "posted_at": int(time.time())}
        self.teams_posts.append(row)
        return row

    # ------------------------------------------------------------------- ERP
    def seed_erp(self, company: str, *, actuals: dict[str, float],
                 budget: dict[str, float], kpis: dict[str, float] | None = None) -> None:
        self.erp_records[str(company)] = {
            "actuals": dict(actuals), "budget": dict(budget), "kpis": dict(kpis or {})
        }

    def read_erp(self, company: str) -> dict[str, Any]:
        """Read-only ERP access. There is intentionally no post/approve method."""
        return dict(self.erp_records[str(company)])

    def erp_surface_actions(self) -> list[str]:
        """The exposed ERP action surface, for acceptance tests."""
        return ["read"]
