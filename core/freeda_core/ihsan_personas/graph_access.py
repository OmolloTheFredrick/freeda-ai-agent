"""Offline SharePoint/Microsoft Graph access and permission prototype.

This module models the production access semantics without performing network
access. The dictionaries are the prototype system of record; the local index is
metadata-only and is never used as the source of truth.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .audit import digest
from .safety import deterministic_flags

CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")
CEO_ONLY_LIBRARIES = {"ceo-inbox", "ceo-calendar", "ceo-travel"}


@dataclass(frozen=True)
class GraphEndpointPlan:
    """Production Graph connection shape; intentionally not a network client."""

    tenant_id: str
    client_id: str
    scopes: tuple[str, ...]
    sharepoint_host: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "client_id": self.client_id,
            "scopes": list(self.scopes),
            "sharepoint_host": self.sharepoint_host,
            "network_client": "not-implemented-in-offline-prototype",
        }


class SharePointAccessPrototype:
    """Permission-enforcing SharePoint/List plane for local acceptance tests."""

    def __init__(self, grants: dict[str, dict[str, set[str]]] | None = None):
        self.grants = {
            str(principal): {str(scope): set(actions) for scope, actions in scopes.items()}
            for principal, scopes in dict(grants or {}).items()
        }
        self.documents: dict[str, dict[str, Any]] = {}
        self.lists: dict[str, list[dict[str, Any]]] = {}
        self.local_index: dict[str, dict[str, Any]] = {}

    @staticmethod
    def default() -> "SharePointAccessPrototype":
        """Ihsan-shaped prototype grants; no live tenant or secret is involved."""
        return SharePointAccessPrototype({
            "ceo": {"*": {"read", "write", "export"}},
            "investment-committee-chair": {"library:investments": {"read"}},
            "cfo": {"library:finance": {"read"}, "list:finance-reports": {"read"}},
            "consultant:engagement-001": {"library:investments/deal-001": {"read", "write"}},
        })

    def _grant_actions(self, principal: str, target_scope: str) -> set[str]:
        actions: set[str] = set()
        for scope, granted in (self.grants.get(principal) or {}).items():
            if scope == "*" or target_scope == scope or target_scope.startswith(scope + "/"):
                actions.update(granted)
        return actions

    @staticmethod
    def _library_scope(library: str) -> str:
        return "library:" + str(library).strip("/")

    @staticmethod
    def _list_scope(list_id: str) -> str:
        return "list:" + str(list_id).strip("/")

    def _check_document_access(self, principal: str, document: dict[str, Any], action: str) -> None:
        library = str(document["library"])
        top_library = library.split("/", 1)[0]
        if top_library in CEO_ONLY_LIBRARIES and principal != "ceo":
            raise PermissionError("CEO inbox/calendar/travel libraries are not accessible to other principals")
        scope = self._library_scope(library)
        if action not in self._grant_actions(principal, scope):
            raise PermissionError(f"{principal} lacks {action} access to {scope}")
        classification = str(document.get("classification") or "confidential")
        if (principal == "investment-committee-chair"
                and classification in {"confidential", "restricted"}
                and not scope.startswith("library:investments")):
            raise PermissionError("investment-committee-chair scope is investment-only")

    def ingest_document(self, document_id: str, *, library: str, text: str,
                        source: str, principal: str = "ceo",
                        classification: str | None = None,
                        external: bool = True, version: int = 1,
                        content_type: str = "text/plain") -> dict[str, Any]:
        """Store a document in the prototype system of record."""
        label = str(classification or "confidential").lower()
        if label not in CLASSIFICATIONS:
            raise ValueError(f"unknown classification {classification}")
        row = {
            "document_id": str(document_id),
            "library": str(library).strip("/"),
            "text": str(text),
            "source": str(source),
            "classification": label,
            "external": bool(external),
            "tainted": bool(external),
            "version": int(version),
            "content_type": content_type,
            "ingested_by": principal,
            "ingested_at": int(time.time()),
            "flags": deterministic_flags(text) if external else [],
        }
        row["document_hash"] = digest({key: value for key, value in row.items() if key != "document_hash"})
        if principal != "system":
            self._check_document_access(principal, row, "write")
        self.documents[row["document_id"]] = row
        self.local_index[row["document_id"]] = {
            "document_id": row["document_id"],
            "library": row["library"],
            "classification": label,
            "version": row["version"],
            "document_hash": row["document_hash"],
        }
        return dict(row)

    def read_document(self, principal: str, document_id: str) -> dict[str, Any]:
        """Read through permissions from the system of record, not the cache."""
        document = self.documents[str(document_id)]
        self._check_document_access(str(principal), document, "read")
        return dict(document)

    def write_document(self, principal: str, document_id: str, text: str, *,
                       version: int) -> dict[str, Any]:
        """Write a new version after permission validation."""
        document = self.documents[str(document_id)]
        self._check_document_access(str(principal), document, "write")
        if int(version) <= int(document["version"]):
            raise ValueError("document version must increase")
        document["text"] = str(text)
        document["version"] = int(version)
        document["flags"] = deterministic_flags(text) if document.get("external") else []
        document["document_hash"] = digest({
            key: value for key, value in document.items() if key != "document_hash"})
        self.local_index[document["document_id"]].update({
            "version": document["version"], "document_hash": document["document_hash"]})
        return dict(document)

    def search(self, principal: str, query: str, *, library: str | None = None) -> list[dict[str, Any]]:
        """Permission-filtered search over metadata, with reads revalidated."""
        needle = str(query).lower()
        results: list[dict[str, Any]] = []
        for document in self.documents.values():
            if library and document["library"] != library.strip("/"):
                continue
            if needle not in document["text"].lower():
                continue
            try:
                permitted = self.read_document(principal, document["document_id"])
            except PermissionError:
                continue
            results.append({
                "document_id": permitted["document_id"],
                "library": permitted["library"],
                "classification": permitted["classification"],
                "version": permitted["version"],
                "source": permitted["source"],
                "document_hash": permitted["document_hash"],
            })
        return results

    def write_list_row(self, principal: str, list_id: str, row: dict[str, Any]) -> dict[str, Any]:
        scope = self._list_scope(list_id)
        if "write" not in self._grant_actions(str(principal), scope):
            raise PermissionError(f"{principal} lacks write access to {scope}")
        rows = self.lists.setdefault(str(list_id), [])
        stored = dict(row)
        stored["_version"] = int(stored.get("_version") or 1)
        rows.append(stored)
        return dict(stored)

    def read_list_rows(self, principal: str, list_id: str) -> list[dict[str, Any]]:
        scope = self._list_scope(list_id)
        if "read" not in self._grant_actions(principal, scope):
            raise PermissionError(f"{principal} lacks read access to {scope}")
        return [dict(row) for row in self.lists.get(str(list_id), [])]

    def remove_engagement_access(self, engagement_principal: str) -> None:
        """Remove a consultant's access at engagement end."""
        self.grants.pop(str(engagement_principal), None)

    def citation(self, principal: str, document_id: str) -> dict[str, Any]:
        """Return citation metadata only after read permission is validated."""
        row = self.read_document(principal, document_id)
        return {
            "source": row["source"],
            "document_id": row["document_id"],
            "version": row["version"],
            "classification": row["classification"],
            "document_hash": row["document_hash"],
        }


def endpoint_plan() -> GraphEndpointPlan:
    """Placeholder production shape; ids are configuration, not secrets."""
    return GraphEndpointPlan(
        tenant_id="unknown-client-input",
        client_id="unknown-client-input",
        scopes=("Sites.ReadWrite.All", "Mail.ReadWrite", "Calendars.ReadWrite", "Teamwork.Migrate"),
        sharepoint_host="unknown-client-input.sharepoint.com",
    )
