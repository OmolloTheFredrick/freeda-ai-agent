"""Append-only, hash-chained audit journal for the offline Ihsan prototype."""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _jsonable(value: Any) -> Any:
    """Convert real artifact objects into a stable serialisable form: dataclasses
    to their field dicts, dates and datetimes to ISO strings, sets to sorted
    lists. Anything else passes through for json to handle or reject."""
    import dataclasses
    from datetime import date as _date, datetime as _datetime

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (_datetime, _date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_jsonable(v) for v in value)
    return value


def canonical_json(value: Any) -> str:
    """Stable JSON used for audit hashes and artifact hashes."""
    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        payload = bytes(value)
    elif isinstance(value, str):
        payload = value.encode("utf-8")
    else:
        payload = canonical_json(value).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def audit_schema_path() -> Path:
    """Repository schema for one audit event row."""
    return (Path(__file__).resolve().parents[3] / "docs" / "ihsan" / "schemas"
            / "audit-event.schema.json")


def audit_event_schema_errors(event: dict[str, Any]) -> list[str]:
    """Validate one audit row when jsonschema is available."""
    try:
        import jsonschema
    except Exception:  # noqa: BLE001 - optional validation dependency
        return ["jsonschema-unavailable: audit schema not checked"]
    schema = json.loads(audit_schema_path().read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.FormatChecker())
    errors: list[str] = []
    for error in validator.iter_errors(event):
        path = ".".join(str(part) for part in error.absolute_path)
        errors.append(f"{path or '<root>'}: {error.message}")
    return errors


class AuditJournal:
    """A small tamper-evident JSONL journal.

    It is deliberately local and exportable. The production design requires a
    seven-year retention policy; this prototype records that policy as metadata
    but does not claim to be the production store.
    """

    def __init__(self, path: Path | str, *, clock: Callable[[], str] = utc_now):
        self.path = Path(path)
        self.clock = clock
        self.retention_years = 7
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("", encoding="utf-8")

    def _last_hash(self) -> str:
        last = "0" * 64
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return last
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                last = str(json.loads(line).get("hash") or last)
            except ValueError:
                pass
            break
        return last

    def append(self, event_type: str, **fields: Any) -> dict[str, Any]:
        """Append one event and return the stored row, including its hash."""
        event = {
            "timestamp": self.clock(),
            "event_type": str(event_type),
            "retention_years": self.retention_years,
            **fields,
        }
        event["prev_hash"] = self._last_hash()
        event["hash"] = digest({"event": event, "prev_hash": event["prev_hash"]})
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical_json(event) + "\n")
        return dict(event)

    def entries(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def verify(self) -> dict[str, Any]:
        """Verify hash continuity. ``valid`` is false after any mutation."""
        previous = "0" * 64
        errors: list[str] = []
        schema_errors: list[str] = []
        rows = self.entries()
        for index, row in enumerate(rows, start=1):
            if row.get("prev_hash") != previous:
                errors.append(f"row {index}: previous-hash chain break")
            expected = dict(row)
            stored_hash = str(expected.pop("hash", ""))
            if digest({"event": expected, "prev_hash": expected.get("prev_hash")}) != stored_hash:
                errors.append(f"row {index}: content hash mismatch")
            for issue in audit_event_schema_errors(row):
                schema_errors.append(f"row {index}: {issue}")
            previous = stored_hash
        return {"valid": not errors and not schema_errors, "entries": len(rows),
                "errors": errors, "schema_errors": schema_errors}

    def export(self, destination: Path | str) -> dict[str, Any]:
        """Copy the journal and write a small verification manifest."""
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.path, dest)
        manifest = {"source": str(self.path), "export": str(dest),
                    "verification": self.verify(), "retention_years": self.retention_years}
        manifest_path = dest.with_suffix(dest.suffix + ".manifest.json")
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {"path": str(dest), "manifest": str(manifest_path), **self.verify()}
