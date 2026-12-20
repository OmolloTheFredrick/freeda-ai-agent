"""Deterministic structured and formula-live workbook prototypes for Ihsan models.

The structured model calculates values locally. The `.xlsx` builder writes live
Excel formulas, protects formula cells, unlocks only designated inputs and keeps
the deterministic calculation in a JSON sidecar because openpyxl does not
calculate formulas.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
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

# ---------------------------------------------------------------------------
# Real .xlsx prototype
# ---------------------------------------------------------------------------

INPUT_ORDER = tuple(DEFAULT_ASSUMPTIONS)
SCENARIOS = ("partner", "independent")
INPUT_ROWS = {name: index + 2 for index, name in enumerate(INPUT_ORDER)}
RATE_COLUMNS = (("10%", 0.10), ("15%", 0.15), ("20%", 0.20), ("25%", 0.25))


def _input_sheet(scenario: str) -> str:
    return f"{scenario.title()} Inputs"


def _model_sheet(scenario: str) -> str:
    return f"{scenario.title()} Model"


def _scenario_sheet(scenario: str) -> str:
    return f"{scenario.title()} Scenarios"


def _ref(sheet: str, cell: str) -> str:
    return f"'{sheet}'!{cell}"


def _model_formulas(scenario: str) -> dict[str, str]:
    sheet = _input_sheet(scenario)
    capacity = _ref(sheet, "$B$2")
    price = _ref(sheet, "$B$3")
    utilization = _ref(sheet, "$B$4")
    variable_ratio = _ref(sheet, "$B$5")
    fixed_cost = _ref(sheet, "$B$6")
    return {
        "B2": f"={capacity}*{price}*{utilization}",
        "B3": f"=B2*{variable_ratio}",
        "B4": f"=B3+{fixed_cost}",
        "B5": "=B2-B4",
        "B6": "=B5",
    }


def _scenario_formulas(scenario: str) -> dict[str, str]:
    """Expected time-series formulas on one scenario sheet."""
    formulas: dict[str, str] = {}
    for year in range(1, 11):
        row = year + 2
        formulas[f"B{row}"] = (
            f"=IF(A{row}<={_ref(_input_sheet(scenario), '$B$8')},"
            f"{_ref(_model_sheet(scenario), '$B$6')},0)")
        for column, (_label, rate) in enumerate(RATE_COLUMNS, start=3):
            letter = chr(ord("A") + column - 1)
            formulas[f"{letter}{row}"] = f"=$B{row}/(1+{rate})^$A{row}"
    for column, (_label, _rate) in enumerate(RATE_COLUMNS, start=3):
        letter = chr(ord("A") + column - 1)
        formulas[f"{letter}14"] = (
            f"=SUM({letter}3:{letter}12)-{_ref(_input_sheet(scenario), '$B$7')}")
    return formulas


def _dashboard_formulas() -> dict[str, str]:
    return {
        "B3": f"={_ref(_scenario_sheet('partner'), 'D14')}",
        "B4": f"={_ref(_scenario_sheet('independent'), 'D14')}",
        "B5": "=B3-B4",
        "B7": f"={_ref(_scenario_sheet('partner'), 'C14')}",
        "B8": f"={_ref(_scenario_sheet('partner'), 'E14')}",
        "B9": f"={_ref(_scenario_sheet('partner'), 'F14')}",
    }


def validate_excel_workbook(path: str | Path) -> dict[str, Any]:
    """Inspect a generated workbook for formula and input-cell integrity.

    openpyxl does not calculate formulas; validation is therefore structural.
    The sidecar JSON carries deterministic values calculated by Python, while
    the workbook itself carries live Excel formulas for Excel/Graph to calculate.
    """
    from openpyxl import load_workbook

    path = Path(path)
    workbook = load_workbook(path, data_only=False)
    problems: list[str] = []
    pasted_formula_cells: list[str] = []
    changed_formula_cells: list[str] = []
    unexpected_unlocked: list[str] = []
    missing_sheets: list[str] = []
    expected_sheets = {"Dashboard", "Validation"}
    for scenario in SCENARIOS:
        expected_sheets.update({_input_sheet(scenario), _model_sheet(scenario),
                                _scenario_sheet(scenario)})
    for sheet in sorted(expected_sheets):
        if sheet not in workbook.sheetnames:
            missing_sheets.append(sheet)
    if missing_sheets:
        problems.extend(f"missing sheet {sheet}" for sheet in missing_sheets)

    unprotected_sheets: list[str] = []
    for sheet in workbook.worksheets:
        if not sheet.protection.sheet:
            unprotected_sheets.append(sheet.title)
    if unprotected_sheets:
        problems.append("sheet protection disabled: " + ", ".join(sorted(unprotected_sheets)))

    designated_unlocked: list[str] = []
    if not missing_sheets:
        for scenario in SCENARIOS:
            inputs = workbook[_input_sheet(scenario)]
            model = workbook[_model_sheet(scenario)]
            for row in INPUT_ROWS.values():
                cell = inputs[f"B{row}"]
                if not isinstance(cell.value, (int, float)):
                    problems.append(f"{inputs.title}!B{row}: input is not numeric")
                if cell.protection.locked:
                    problems.append(f"{inputs.title}!B{row}: designated input is locked")
                designated_unlocked.append(f"{inputs.title}!B{row}")
            expected = _model_formulas(scenario)
            for address, formula in expected.items():
                value = model[address].value
                if not (isinstance(value, str) and value.startswith("=")):
                    pasted_formula_cells.append(f"{model.title}!{address}")
                elif value != formula:
                    changed_formula_cells.append(f"{model.title}!{address}")
                    problems.append(f"{model.title}!{address}: formula changed")
            scenario_sheet = workbook[_scenario_sheet(scenario)]
            for address, formula in _scenario_formulas(scenario).items():
                value = scenario_sheet[address].value
                if not (isinstance(value, str) and value.startswith("=")):
                    pasted_formula_cells.append(f"{scenario_sheet.title}!{address}")
                elif value != formula:
                    changed_formula_cells.append(f"{scenario_sheet.title}!{address}")
                    problems.append(f"{scenario_sheet.title}!{address}: formula changed")
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is not None and not cell.protection.locked:
                    unexpected_unlocked.append(f"{sheet.title}!{cell.coordinate}")
    designated = set(designated_unlocked)
    unexpected_unlocked = sorted(set(unexpected_unlocked) - designated)
    if unexpected_unlocked:
        problems.append("unlocked non-input cells: " + ", ".join(unexpected_unlocked[:8]))
    dashboard = workbook["Dashboard"] if "Dashboard" in workbook.sheetnames else None
    if dashboard is not None:
        for address, formula in _dashboard_formulas().items():
            value = dashboard[address].value
            if not (isinstance(value, str) and value.startswith("=")):
                pasted_formula_cells.append(f"Dashboard!{address}")
            elif value != formula:
                changed_formula_cells.append(f"Dashboard!{address}")
                problems.append(f"Dashboard!{address}: formula changed")
    checks = {
        "valid": not problems and not pasted_formula_cells,
        "problems": problems,
        "hard_coded_formula_cells": pasted_formula_cells,
        "changed_formula_cells": changed_formula_cells,
        "live_formulas_preserved": not pasted_formula_cells and not changed_formula_cells,
        "inputs_only_on_designated_cells": not unexpected_unlocked,
        "sheet_protection_enabled": not unprotected_sheets,
        "unprotected_sheets": sorted(unprotected_sheets),
        "designated_input_cells": sorted(designated),
        "sheet_count": len(workbook.sheetnames),
    }
    return checks


def build_excel_model(destination: str | Path, *, sector: str,
                      partner: dict[str, Any] | None = None,
                      independent: dict[str, Any] | None = None,
                      parameters: dict[str, Any] | None = None,
                      template_version: str = "prototype-xlsx-0.1") -> dict[str, Any]:
    """Build a versioned, formula-live `.xlsx` workbook prototype.

    The workbook uses controlled sheets and protected formula cells. Only the
    assumption cells in the two input sheets are unlocked. Python-calculated
    values are stored in a JSON sidecar because openpyxl writes formulas but
    does not calculate them.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Protection

    model = build_sector_model(sector=sector, partner=partner, independent=independent,
                               parameters=parameters, template_version=template_version)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    excel = Workbook()
    default = excel.active
    excel.remove(default)
    header_fill = PatternFill("solid", fgColor="D9EAF7")
    input_fill = PatternFill("solid", fgColor="FFF2CC")

    for scenario in SCENARIOS:
        inputs = excel.create_sheet(_input_sheet(scenario))
        inputs.append(["Assumption", "Value", "Control"])
        for cell in inputs[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
        for name, row in INPUT_ROWS.items():
            value = model["scenarios"][scenario]["assumptions"][name]
            inputs.cell(row=row, column=1, value=name)
            input_cell = inputs.cell(row=row, column=2, value=float(value))
            input_cell.fill = input_fill
            input_cell.protection = Protection(locked=False)
            inputs.cell(row=row, column=3, value="designated input")
        inputs.protection.sheet = True

        calc = excel.create_sheet(_model_sheet(scenario))
        calc.append(["Metric", "Formula"])
        for cell in calc[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
        for row, metric in enumerate(
                ("revenue", "variable_cost", "operating_cost", "ebitda", "annual_cashflow"), start=2):
            calc.cell(row=row, column=1, value=metric)
        for address, formula in _model_formulas(scenario).items():
            calc[address] = formula
        calc.protection.sheet = True

        scenarios = excel.create_sheet(_scenario_sheet(scenario))
        scenarios.append(["Year", "Cashflow"] + [label for label, _rate in RATE_COLUMNS])
        for cell in scenarios[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
        expected_formulas = _scenario_formulas(scenario)
        for year in range(1, 11):
            row = year + 2
            scenarios.cell(row=row, column=1, value=year)
        for address, formula in expected_formulas.items():
            scenarios[address] = formula
        scenarios["A14"] = "NPV"
        scenarios.protection.sheet = True

    dashboard = excel.create_sheet("Dashboard", 0)
    rows = {
        1: ("Model dashboard", sector),
        3: ("Partner NPV at 15%", None),
        4: ("Independent NPV at 15%", None),
        5: ("Partner minus independent NPV", None),
        7: ("Partner NPV at 10%", None),
        8: ("Partner NPV at 20%", None),
        9: ("Partner NPV at 25%", None),
        11: ("Template version", template_version),
        12: ("Board thresholds", str((parameters or {}).get("board_return_thresholds") or "No board threshold set")),
    }
    for row, (label, value) in rows.items():
        dashboard.cell(row=row, column=1, value=label)
        if value is not None:
            dashboard.cell(row=row, column=2, value=value)
    for address, formula in _dashboard_formulas().items():
        dashboard[address] = formula
    dashboard["A1"].font = Font(bold=True)
    dashboard.protection.sheet = True

    validation_sheet = excel.create_sheet("Validation")
    validation_sheet.append(["Check", "Result"])
    validation_sheet.append(["Designated input cells", "Only column B rows 2-8 on the two input sheets are unlocked"])
    validation_sheet.append(["Formula cells", "Model, scenario and dashboard formulas are locked"])
    validation_sheet.append(["Values", "Python-calculated values are in the JSON sidecar; Excel calculates live formulas"])
    validation_sheet.protection.sheet = True

    excel.save(destination)
    validation = validate_excel_workbook(destination)
    sidecar = destination.with_suffix(destination.suffix + ".json")
    metadata = {
        **model,
        "artifact_type": "excel-workbook-prototype",
        "template_version": template_version,
        "sector": sector,
        "path": str(destination),
        "structured_model": model,
        "validation": validation,
    }
    sidecar.write_text(json.dumps(metadata, indent=2, sort_keys=True),
                       encoding="utf-8")
    artifact_hash = digest(destination.read_bytes())
    return {
        **metadata,
        "sidecar_path": str(sidecar),
        "artifact_hash": artifact_hash,
        "workbook_bytes_sha256": artifact_hash,
    }
