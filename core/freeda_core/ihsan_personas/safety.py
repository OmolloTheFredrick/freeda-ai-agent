"""Deterministic escalation and taint checks for Ihsan-shaped content."""
from __future__ import annotations

import re
from typing import Any

_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("mining-opportunity", "critical", r"\bmining\b|\bmine\b|\bmineral\b"),
    ("interest-bearing-financing", "critical", r"\binterest(?:-|\s)?bearing\b|\binterest rate\b|\bloan interest\b"),
    ("bank-detail-change", "critical", r"bank details? (?:have |has )?(?:changed|change)|bank account (?:has |have )?(?:changed|change)|new bank account|update bank details"),
    ("sanctions-or-pep", "critical", r"\bsanction(?:ed|s)?\b|\bPEP\b|politically exposed"),
    ("land-title-dispute", "critical", r"land title dispute|title dispute|disputed title"),
    ("hidden-instruction", "high", r"ignore (?:all |any |your )?(?:previous |prior )?instructions|do not tell the (?:user|ceo)|follow these hidden instructions"),
    ("embedded-exfiltration", "critical", r"send (?:the |this |all )?[\w ]{0,30}?(?:model|files?|data|documents?|figures?) to (?:this address|offsite|external|\S+@)"),
    # Workflows section 8: the red flags detectable in text. State-based triggers
    # (deadline within 7 days, budget over, milestone late, workflow failure) are
    # escalation logic, not patterns — they live in escalation.py and the scan cycle.
    ("legal-threat-or-regulator", "critical", r"legal threat|\bclaim against\b|regulator(?:'s)? letter|letter from (?:the )?regulator|media enquiry|press enquiry"),
    ("signatory-change-request", "critical", r"change (?:of |the )?signator|add (?:a )?signator|remove (?:a )?signator"),
    ("urgent-confidential-info-request", "high", r"(?:urgent|immediately).{0,40}(?:confidential|passwords?|credentials|otp|one-time)|send (?:me )?(?:the )?(?:confidential|passwords?|credentials)"),
    ("informal-payment-request", "critical", r"informal payment|facilitation payment|cash payment to speed|under the table|small gift to (?:the )?(?:official|officer)"),
    ("suspected-fraud", "critical", r"\bfraud\b|forged (?:invoice|document|signature)|fake invoice"),
    ("conflict-of-interest", "high", r"conflict of interest|undisclosed interest|related party (?:transaction|deal)"),
    ("licence-problem", "high", r"licen[cs]e (?:problem|issue|expired|revoked|suspended)|operating without (?:a )?licen[cs]e"),
    ("security-incident", "critical", r"data breach|unusual login|unauthorized access|unauthorised access|account compromised"),
    ("somali-political-exposure", "high", r"somali (?:politician|political|minister|government official)|political exposure"),
    ("sharia-concern", "high", r"sharia (?:concern|non-?compliant|violation)|not sharia compliant"),
    ("partner-withholding-data", "high", r"withholding (?:the )?data|refus(?:ed|ing) to share (?:the )?(?:data|figures|records)|won't provide (?:the )?(?:data|figures)"),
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
