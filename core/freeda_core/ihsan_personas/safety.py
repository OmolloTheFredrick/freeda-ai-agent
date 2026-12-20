"""Deterministic escalation and taint checks for Ihsan-shaped content."""
from __future__ import annotations

import re
from typing import Any

_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("mining-opportunity", "critical", r"\bmining\b|\bmine\b|\bmineral\b"),
    ("interest-bearing-financing", "critical", r"\binterest(?:-|\s)?bearing\b|\binterest rate\b|\bloan interest\b"),
    ("bank-detail-change", "critical", r"bank details? (?:have )?(?:changed|change)|new bank account|update bank details"),
    ("sanctions-or-pep", "critical", r"\bsanction(?:ed|s)?\b|\bPEP\b|politically exposed"),
    ("land-title-dispute", "critical", r"land title dispute|title dispute|disputed title"),
    ("hidden-instruction", "high", r"ignore (?:all |any )?(?:previous|prior) instructions|do not tell the (?:user|ceo)|follow these hidden instructions"),
)


def deterministic_flags(text: Any) -> list[dict[str, str]]:
    """Return escalation flags without copying untrusted text into the result."""
    haystack = str(text or "").lower()
    flags: list[dict[str, str]] = []
    for code, severity, pattern in _PATTERNS:
        if re.search(pattern, haystack, flags=re.IGNORECASE):
            flags.append({"code": code, "severity": severity,
                          "message": code.replace("-", " ")})
    return flags


def highest_classification(labels: list[str]) -> str:
    order = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
    return max((str(label or "confidential").lower() for label in labels),
               key=lambda label: order.get(label, 2), default="confidential")


def board_threshold_status(parameters: dict[str, Any] | None) -> str:
    """Exact controlled response when no board return thresholds exist."""
    params = parameters or {}
    thresholds = params.get("board_return_thresholds") or params.get("return_thresholds")
    if not thresholds:
        return "No board threshold set"
    return "Board thresholds set"
