"""Controlled-record store with owner enforcement, validation and versioning."""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any

from .audit import AuditJournal
from .controlbook import Controlbook


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value))


class RegisterStore:
    """JSON-backed prototype of the SharePoint/List system of record."""

    def __init__(self, root: Path | str, controlbook: Controlbook,
                 audit: AuditJournal | None = None):
        self.root = Path(root)
        self.controlbook = controlbook
        self.audit = audit
        self.root.mkdir(parents=True, exist_ok=True)

    def definition(self, register_id: str) -> dict[str, Any]:
        try:
            return self.controlbook.registers[register_id]
        except KeyError as exc:
            raise KeyError(f"unknown controlled record {register_id}") from exc

    def _path(self, register_id: str) -> Path:
        safe = register_id.replace("/", "_")
        return self.root / f"{safe}.json"

    def _load(self, register_id: str) -> dict[str, Any]:
        path = self._path(register_id)
        if not path.exists():
            return {"register_id": register_id, "rows": [], "history": []}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: invalid register state")
        data.setdefault("rows", [])
        data.setdefault("history", [])
        return data

    def _save(self, register_id: str, state: dict[str, Any]) -> None:
        path = self._path(register_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(path)

    def can_read(self, register_id: str, reader: str) -> bool:
        definition = self.definition(register_id)
        return reader == definition.get("owner_persona") or reader in set(definition.get("readers") or [])

    def read(self, register_id: str, *, reader: str) -> list[dict[str, Any]]:
        if not self.can_read(register_id, reader):
            raise PermissionError(f"{reader} may not read {register_id}")
        return _copy(self._load(register_id)["rows"])

    def _validate_row(self, definition: dict[str, Any], row: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        types = {
            "text": str,
            "url": str,
            "date": str,
            "datetime": str,
            "number": (int, float),
            "boolean": bool,
            "list": list,
            "object": dict,
        }
        for field in definition.get("core_fields") or []:
            name = str(field.get("name") or "")
            required = bool(field.get("required"))
            if required and (name not in row or row.get(name) in (None, "")):
                errors.append(f"missing required field {name}")
                continue
            if name in row and row.get(name) is not None:
                expected = types.get(str(field.get("type") or "text"), object)
                if expected is not object and not isinstance(row.get(name), expected):
                    errors.append(f"field {name} is not {field.get('type')}")
        return errors

    def _key_field(self, definition: dict[str, Any]) -> str:
        fields = definition.get("core_fields") or []
        # Collections of documents are keyed by their document id, not by the
        # deal/matter foreign key that happens to appear first in the inventory.
        for preferred in ("document_id", "artifact_id", "event_id", "obligation_id"):
            if any(str(field.get("name") or "") == preferred and field.get("required")
                   for field in fields):
                return preferred
        for field in fields:
            name = str(field.get("name") or "")
            if field.get("required") and name.endswith("_id"):
                return name
        for field in fields:
            if field.get("required"):
                return str(field.get("name") or "")
        return "id"

    def write(self, register_id: str, persona_id: str, row: dict[str, Any], *,
              source_refs: list[str] | None = None) -> dict[str, Any]:
        """Create or update one row. Only the owning persona may write."""
        definition = self.definition(register_id)
        owner = str(definition.get("owner_persona") or "")
        if persona_id != owner:
            raise PermissionError(f"{persona_id} may not write {register_id}; owner is {owner}")
        row = _copy(row)
        row.setdefault("classification", str(definition.get("classification") or "confidential"))
        errors = self._validate_row(definition, row)
        if errors:
            raise ValueError(f"{register_id}: " + "; ".join(errors))
        state = self._load(register_id)
        key_field = self._key_field(definition)
        key = str(row.get(key_field) or "")
        if not key:
            raise ValueError(f"{register_id}: missing key field {key_field}")
        now = int(time.time())
        rows = state["rows"]
        existing_index = next((index for index, old in enumerate(rows)
                               if str(old.get(key_field) or "") == key), None)
        version = 1
        if existing_index is not None:
            old = rows[existing_index]
            version = int(old.get("_version") or 1) + 1
            state["history"].append({"key": key, "version": old.get("_version"),
                                     "row": _copy(old), "replaced_at": now})
        row.update({
            "_version": version,
            "_writer": persona_id,
            "_updated_at": now,
            "_sources": list(source_refs or []),
        })
        row.setdefault("_created_at", now)
        row.setdefault("classification", str(definition.get("classification") or "confidential"))
        if existing_index is None:
            rows.append(row)
        else:
            row["_created_at"] = rows[existing_index].get("_created_at", now)
            rows[existing_index] = row
        self._save(register_id, state)
        if self.audit is not None:
            self.audit.append(
                "record_write",
                register=register_id,
                key=key,
                version=version,
                writer=persona_id,
                classification=row.get("classification"),
                source_refs=list(source_refs or []),
            )
        return _copy(row)

    def delegate_write(self, register_id: str, requesting_persona: str,
                       row: dict[str, Any]) -> dict[str, Any]:
        """Record a cross-persona write request instead of violating ownership."""
        definition = self.definition(register_id)
        owner = str(definition.get("owner_persona") or "")
        request = {
            "register": register_id,
            "owner": owner,
            "requested_by": requesting_persona,
            "row_key": str(row.get(self._key_field(definition)) or ""),
            "status": "pending-owner-write",
        }
        if self.audit is not None:
            self.audit.append("record_write_delegated", **request)
        return request

    def export(self, register_id: str, destination: Path | str, *, reader: str,
               fmt: str = "json") -> dict[str, Any]:
        rows = self.read(register_id, reader=reader)
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "csv":
            fields = sorted({key for row in rows for key in row})
            with dest.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
        else:
            dest.write_text(json.dumps(rows, indent=2, sort_keys=True), encoding="utf-8")
        if self.audit is not None:
            self.audit.append("record_export", register=register_id, reader=reader,
                              rows=len(rows), format=fmt, destination=str(dest))
        return {"path": str(dest), "rows": len(rows), "format": fmt}
