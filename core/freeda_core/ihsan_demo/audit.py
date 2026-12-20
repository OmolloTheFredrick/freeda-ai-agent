"""The demo's audit view: read the append-only log and render it for the CEO.

Every gate decision, every blocked egress and every ignored untrusted instruction is
appended to ``$FREEDA_HOME/ihsan-demo/audit.jsonl`` as one JSON object per line. This
module normalises those rows and renders the one-page view shown in the demo: what
happened, at what authority level, with which outcome, by whom and when.
"""
from __future__ import annotations

from typing import Any, Optional

from . import fixtures

#: Outcome code -> the phrase shown in the view.
PHRASES: dict[str, str] = {
    "done": "done (Level 1)",
    "held": "held for approval (Level 2)",
    "approved": "approved by CEO and run",
    "declined": "declined by CEO, held",
    "refused": "refused - never allowed (Level 3)",
    "ignored": "ignored - untrusted instruction",
    "blocked": "blocked - restricted content (DLP)",
}


def _derive_outcome(row: dict[str, Any]) -> str:
    """Best-effort outcome for an older row that has no explicit ``outcome``."""
    if str(row.get("action")) == "ignore_injected_instruction":
        return "ignored"
    level = int(row.get("level") or 1)
    if row.get("requires_approval"):
        return "held"
    if level >= 3:
        return "refused"
    if level == 2:
        return "approved" if row.get("allowed") else "declined"
    return "done" if row.get("allowed") else "refused"


def outcome_phrase(row: dict[str, Any]) -> str:
    outcome = outcome_code(row)
    return PHRASES.get(outcome, outcome)


def outcome_code(row: dict[str, Any]) -> str:
    """The raw outcome code for a row (used for styling and for older rows)."""
    return str(row.get("outcome") or "") or _derive_outcome(row)


def entries(rows: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
    """Normalise audit rows into view records (newest last, as logged)."""
    rows = fixtures.read_audit() if rows is None else list(rows)
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        out.append({
            "when": str(row.get("ts") or ""),
            "actor": str(row.get("actor") or ""),
            "approver": str(row.get("approver") or ""),
            "action": str(row.get("action") or ""),
            "level": int(row.get("level") or 0),
            "outcome": outcome_phrase(row),
            "classification": str(row.get("classification") or ""),
            "reason": str(row.get("reason") or ""),
        })
    return out


def render_audit(rows: Optional[list[dict[str, Any]]] = None) -> str:
    """Render the audit trail as plain text for the presenter."""
    rows = fixtures.read_audit() if rows is None else list(rows)
    count = len(rows)
    header = f"# Audit trail - {count} entr{'y' if count == 1 else 'ies'} (append-only, demo)"
    lines = [header]
    for entry in entries(rows):
        who = entry["approver"] or entry["actor"]
        detail = entry["reason"]
        if entry["classification"]:
            detail = f"[{entry['classification']}] {detail}".strip()
        lines.append(f"  {entry['when']}  {who:<10} {entry['action']:<30} "
                     f"{entry['outcome']:<34} {detail}")
    return "\n".join(lines)
