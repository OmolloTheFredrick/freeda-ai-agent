"""Model analysis — IA §14 rows 1–3.

The workbook builder produces the numbers; this layer asks the questions the
numbers are for. Where partner and independent assumptions diverge, the gap
is the analysis. Where a sector's required structure is absent, the model is
incomplete whatever its NPV says. And a capacity decision made on one option
alone is not a decision — it is a hope with a spreadsheet attached.
"""
from __future__ import annotations

from typing import Any

# what each sector's model must carry — missing pieces are named, never waived
SECTOR_REQUIREMENTS = {
    "real-estate": ("contingency", "sales-or-leasing-plan", "rental-scenario"),
    "fisheries": ("price evidence", "cold-chain-costs"),
    "agriculture": ("price evidence", "seasonality"),
}


def analyse_partner_independent_gaps(workbook: dict[str, Any], *, divergence_pct: float = 10.0) -> dict:
    """Row 1: every assumption where partner and independent diverge beyond
    the band is flagged with both values — plus missing price data, which is
    the specific gap that makes everything else unverifiable."""
    scenarios = workbook.get("scenarios") or {}
    partner = (scenarios.get("partner") or {}).get("assumptions") or {}
    independent = (scenarios.get("independent") or {}).get("assumptions") or {}
    gaps = []
    for key in sorted(set(partner) & set(independent)):
        p, i = partner[key], independent[key]
        if i and abs(p - i) / abs(i) * 100 > divergence_pct:
            gaps.append({"assumption": key, "partner": p, "independent": i,
                         "divergence_pct": round((p - i) / abs(i) * 100, 1),
                         "code": "partner-independent-gap"})
    missing_price = []
    if not independent.get("price"):
        missing_price.append({"assumption": "price", "code": "missing-price-data",
                              "detail": "no independent price — the partner's price is unverifiable"})
    return {"gaps": gaps, "missing_price_data": missing_price,
            "rule": "gaps are flagged with both values; nothing is reconciled quietly"}


def check_sector_requirements(sector: str, inputs: dict[str, Any]) -> dict:
    """Row 2: a model that lacks its sector's required structure is incomplete
    — the missing pieces are named before any number is discussed."""
    required = SECTOR_REQUIREMENTS.get(sector, ())
    missing = [item for item in required if not inputs.get(item)]
    return {"sector": sector, "required": list(required), "missing": missing,
            "complete": not missing,
            "rule": "structure before numbers — an incomplete model is not a pessimistic one, it is no model"}


def compare_capacity_options(base: dict[str, float], options: list[dict[str, Any]],
                             build_model) -> dict:
    """Row 3: two or more capacity options side by side — same assumptions,
    different capacity, NPV and IRR at every rate, so the choice is visible
    rather than implied."""
    columns = []
    for option in options:
        overrides = dict(base)
        overrides["capacity"] = float(option["capacity"])
        model = build_model(sector=option.get("sector", ""), independent=overrides, partner={})
        scenario = model["scenarios"]["independent"]
        columns.append({"label": option.get("label", f"{option['capacity']:g} units"),
                        "capacity": option["capacity"],
                        "npv": scenario["npv"], "irr": scenario["irr"]})
    best = max(columns, key=lambda c: c["npv"].get("15%", float("-inf"))) if columns else None
    return {"options": columns, "best_at_15pct": best["label"] if best else None,
            "rule": "the comparison is shown; the choice is the investment committee's"}
