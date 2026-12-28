"""Partner-plan arithmetic and consistency checking — IA §14 test 4.

A partner's cost plan arrives with the numbers already in it. Four kinds of
wrong are findable without any judgement at all, so they are checked
structurally: a stated total that does not match its lines, prices outside
the reference bands the fund already holds, required cost categories that
are simply absent, and the same commodity measured in tons in one line and
kilograms in the next. Plausible-looking arithmetic is where partner plans
hide their optimism; a review that reads the document and admires the prose
has done nothing.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CostLine:
    label: str
    amount: float
    category: str = ""
    unit: str = ""            # "", "ton", "kg", ...
    quantity: float = 0.0
    unit_price: float = 0.0
    commodity: str = ""       # what the price is for, e.g. "fish"


def check_cost_plan(lines: list[CostLine], *, stated_total: float,
                    reference_bands: dict[str, tuple[float, float]] | None = None,
                    required_categories: list[str] | None = None) -> list[dict]:
    """Structural findings only — never judgement dressed as arithmetic."""
    findings: list[dict] = []
    computed = sum(line.amount for line in lines)
    if lines and abs(computed - stated_total) > max(1.0, abs(stated_total) * 0.005):
        findings.append({"code": "total-does-not-match-lines", "severity": "high",
                         "detail": f"stated total {stated_total:,.0f} vs computed {computed:,.0f}",
                         "difference": computed - stated_total})

    bands = reference_bands or {}
    for line in lines:
        band = bands.get(line.commodity.lower()) if line.commodity else None
        if band and line.unit_price:
            low, high = band
            if not low <= line.unit_price <= high:
                findings.append({"code": "price-outside-reference-band", "severity": "high",
                                 "detail": f"{line.commodity} at {line.unit_price:g} vs reference {low:g}–{high:g}",
                                 "line": line.label})

    missing = set(required_categories or []) - {line.category for line in lines if line.category}
    for category in sorted(missing):
        findings.append({"code": "missing-cost-line", "severity": "high",
                         "detail": f"no cost line for {category}", "category": category})

    by_commodity: dict[str, set[str]] = {}
    for line in lines:
        if line.commodity and line.unit:
            by_commodity.setdefault(line.commodity.lower(), set()).add(line.unit.lower())
    for commodity, units in by_commodity.items():
        if len(units) > 1:
            findings.append({"code": "mixed-units", "severity": "high",
                             "detail": f"{commodity} measured in both {sorted(units)} — conversion errors hide here",
                             "commodity": commodity})
    return findings
