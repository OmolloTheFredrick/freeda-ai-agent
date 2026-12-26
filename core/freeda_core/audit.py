"""Append-only audit log (Phase 4; spec §17.2).

``audit.jsonl`` records timestamp, principal, surface, event, tool, gate and a
decision. Content is never written; callers pass ids, counts and hashes only.
Every forget, policy denial, approval and permission edit is expected to land
here, but the writer is deliberately tiny so a failure can never break a turn.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from . import paths


def audit_path() -> Path:
    raw = os.environ.get("FREEDA_AUDIT_LOG")
    return Path(raw).expanduser() if raw else paths.home() / "audit.jsonl"


def arg_hash(value: Any) -> str:
    """A stable hash of free-form arguments; safe to log, never reversible."""
    text = value if isinstance(value, str) else json.dumps(
        value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:16]


def record(event: str, *, principal: str = "", surface: str = "",
           tool: str = "", gate: str = "", decision: str = "",
           **fields: Any) -> dict[str, Any]:
    """Append one audit record and return it. Best-effort; never raises."""
    entry: dict[str, Any] = {
        "ts": round(time.time(), 3),
        "event": str(event),
    }
    for key, value in (("principal", principal), ("surface", surface),
                       ("tool", tool), ("gate", gate), ("decision", decision)):
        if value:
            entry[key] = str(value)
    for key, value in fields.items():
        if value is not None:
            entry[key] = value
    try:
        path = audit_path()
        paths.ensure_private_dir(path.parent)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return entry


def read(limit: int = 0) -> list[dict[str, Any]]:
    """Read audit records oldest-last; ``limit`` keeps the newest when set."""
    try:
        text = audit_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows[-limit:] if limit else rows
