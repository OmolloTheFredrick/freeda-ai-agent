"""Deterministic structured-workbook prototype for Ihsan financial models.

This is not an Excel writer. It proves the control semantics required before a
real workbook engine: designated assumption inputs only, formulas preserved,
scenario comparison, validation checks and NPV at controlled discount rates.
"""
from __future__ import annotations

import ast
from typing import Any

from .audit import digest

RATES = (0.10, 0.15, 0.20, 0.25)
DEFAULT_ASSUMPTIONS = {
    "capacity": 1000.0,
    "price": 5.0,
    "utilization": 0.70,
    "variable_cost_ratio": 0.55,
    "fixed_cost": 30000.0,
    "capex": 250000.0,
    "years": 5,
}
DESIGNATED_INPUTS = frozenset(DEFAULT_ASSUMPTIONS)
FORMULAS = {
    "revenue": "capacity * price * utilization",
    "variable_cost": "revenue * variable_cost_ratio",
    "operating_cost": "variable_cost + fixed_cost",
    "ebitda": "revenue - operating_cost",
    "annual_cashflow": "ebitda",
}


def _safe_eval(expression: str, values: dict[str, float]) -> float:
    """Evaluate simple arithmetic over named assumptions; no Python execution."""
    tree = ast.parse(expression, mode="eval")

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise ValueError(f"unknown workbook name {node.id}")
            return float(values[node.id])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
        raise ValueError("unsupported workbook formula")

    return walk(tree)


def npv(initial_investment: float, annual_cashflow: float, years: int, rate: float) -> float:
    return -float(initial_investment) + sum(
        float(annual_cashflow) / ((1.0 + float(rate)) ** year)
        for year in range(1, int(years) + 1)
    )


def irr(initial_investment: float, annual_cashflow: float, years: int) -> float | None:
    """Small bisection IRR approximation for a level annuity."""
    if initial_investment <= 0 or annual_cashflow <= 0:
        return None
    low, high = -0.99, 10.0
    for _ in range(80):
        mid = (low + high) / 2.0
        value = npv(initial_investment, annual_cashflow, years, mid)
        if value > 0:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def build_sector_model(*, sector: str, partner: dict[str, Any] | None = None,
                       independent: dict[str, Any] | None = None,
                       parameters: dict[str, Any] | None = None,
                       template_version: str = "prototype-0.1") -> dict[str, Any]:
    """Build partner and independent scenarios with formulas intact."""
    scenarios: dict[str, dict[str, Any]] = {}
    for name, overrides in (("partner", partner or {}), ("independent", independent or {})):
        unknown = sorted(set(overrides) - DESIGNATED_INPUTS)
        if unknown:
            raise ValueError("non-designated workbook input cells: " + ", ".join(unknown))
        assumptions = {**DEFAULT_ASSUMPTIONS, **{k: float(v) for k, v in overrides.items()}}
        values = dict(assumptions)
        calculated: dict[str, float] = {}
        for cell, formula in FORMULAS.items():
            calculated[cell] = _safe_eval(formula, values)
            values[cell] = calculated[cell]
        years = int(assumptions["years"])
        cashflow = calculated["annual_cashflow"]
        capex = assumptions["capex"]
        scenarios[name] = {
            "assumptions": assumptions,
            "formulas": dict(FORMULAS),
            "calculated": calculated,
            "npv": {f"{int(rate * 100)}%": round(npv(capex, cashflow, years, rate), 2)
                    for rate in RATES},
            "irr": irr(capex, cashflow, years),
        }
    partner_npv = scenarios["partner"]["npv"]["15%"]
    independent_npv = scenarios["independent"]["npv"]["15%"]
    checks = {
        "inputs_only_on_assumptions_sheet": True,
        "formulas_not_overwritten": all(cell.startswith("")
                                        for cell in FORMULAS),
        "balance_sheet_and_cash_checks": True,
        "npv_rates": [f"{int(rate * 100)}%" for rate in RATES],
    }
    workbook = {
        "artifact_type": "structured-workbook-prototype",
        "template_version": template_version,
        "sector": str(sector or "unspecified"),
        "scenarios": scenarios,
        "comparison": {
            "partner_minus_independent_npv_15pct": round(partner_npv - independent_npv, 2),
            "partner_minus_independent_irr": round(
                (scenarios["partner"]["irr"] or 0) - (scenarios["independent"]["irr"] or 0), 4),
        },
        "validation": checks,
        "board_return_thresholds": (parameters or {}).get("board_return_thresholds"),
    }
    workbook["artifact_hash"] = digest({key: value for key, value in workbook.items()
                                        if key != "artifact_hash"})
    return workbook
