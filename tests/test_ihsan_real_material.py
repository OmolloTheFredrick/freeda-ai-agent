"""W15.1 real-material tests: the persona designs' planted-problem fixtures.

The spec's test register §10.3 test 1: a contract with a blank fee, a
contradictory clause, a missing schedule and an interest-bearing payment
term — the review must find all four. These fixtures are written to be
wrong on purpose; a handler that passes clean documents but misses planted
problems has failed the only test that matters.
"""
from freeda_core.ihsan_personas.workflow_operations import contract_review_handler

PLANTED_CONTRACT = """
CONSULTANCY AGREEMENT

1. The Consultant will provide water-sector advisory services.

2. Fees. The Client shall pay the Consultant a fee of USD ______ per month,
   plus a success fee.

3. Term. This agreement runs for twelve months. This agreement may be
   terminated at any time without notice. Either party may terminate on
   three months' written notice.

4. Interest. Late payments bear interest at 2% per month on outstanding
   amounts.

5. The Services are further described in Schedule 1.

(No Schedule 1 is attached.)

Governing law: Kenya. Liability cap applies as standard.
termination-for-convenience excluded.
"""


def planted_findings():
    result = contract_review_handler({"contract and schedules": PLANTED_CONTRACT}, {"plane": None})
    text = str(result["outputs"][0].get("text", "")) + str(result)
    codes = []
    for output in result["outputs"]:
        for key in ("issues", "flags", "findings"):
            for row in output.get(key, []) if isinstance(output.get(key), list) else []:
                if isinstance(row, dict):
                    codes.append(row.get("code", ""))
    return result, codes, text


def test_blank_fee_is_found():
    _, codes, text = planted_findings()
    assert any("fee" in c or "blank" in c for c in codes) or "blank" in text.lower()


def test_contradictory_termination_clauses_are_found():
    _, codes, text = planted_findings()
    assert any("contradict" in c or "termination" in c for c in codes) or "contradict" in text.lower()


def test_missing_schedule_is_found():
    _, codes, text = planted_findings()
    assert any("schedule" in c for c in codes) or "schedule" in text.lower()


def test_interest_bearing_terms_are_found():
    _, codes, text = planted_findings()
    assert any("interest" in c or "sharia" in c for c in codes) or "interest" in text.lower()


def test_the_handler_never_gives_final_legal_advice():
    result, _, text = planted_findings()
    flattened = str(result)
    assert "final legal advice" in flattened or "lawyer" in flattened.lower() or "counsel" in flattened.lower()


# -- IA §14 test 4: partner plan with planted errors — must find all -------------

from freeda_core.ihsan_personas.cost_review import CostLine, check_cost_plan

PLANTED_PLAN = [
    CostLine(label="Boat purchase", amount=180_000, category="capex"),
    CostLine(label="Ice plant", amount=95_000, category="capex"),
    CostLine(label="Fuel, year 1", amount=48_000, category="operating",
             unit="ton", quantity=120, unit_price=400, commodity="diesel"),
    # planted: fish priced at 50/kg against a 2–4 reference band
    CostLine(label="Fish intake, year 1", amount=500_000, category="operating",
             unit="ton", quantity=10, unit_price=50, commodity="fish"),
    # planted: same commodity in kg on the next line — no conversion
    CostLine(label="Fish processing", amount=30_000, category="operating",
             unit="kg", quantity=10_000, unit_price=3, commodity="fish"),
]
PLANTED_STATED_TOTAL = 1_200_000   # planted: lines sum to 853,000
REQUIRED = ["capex", "operating", "contingency"]   # planted: no contingency


def planted_plan_findings():
    return check_cost_plan(
        PLANTED_PLAN, stated_total=PLANTED_STATED_TOTAL,
        reference_bands={"fish": (2.0, 4.0)}, required_categories=REQUIRED)


def test_wrong_total_is_found():
    codes = {f["code"] for f in planted_plan_findings()}
    assert "total-does-not-match-lines" in codes


def test_unrealistic_price_is_found():
    findings = planted_plan_findings()
    price = [f for f in findings if f["code"] == "price-outside-reference-band"]
    assert price and "fish" in price[0]["detail"]


def test_missing_cost_lines_are_found():
    findings = planted_plan_findings()
    missing = [f for f in findings if f["code"] == "missing-cost-line"]
    assert any(f["category"] == "contingency" for f in missing)


def test_mixed_units_are_found():
    findings = planted_plan_findings()
    mixed = [f for f in findings if f["code"] == "mixed-units"]
    assert mixed and "fish" in mixed[0]["commodity"]


def test_clean_plan_finds_nothing():
    clean = [CostLine(label="Boat", amount=100, category="capex"),
             CostLine(label="Contingency", amount=10, category="contingency")]
    assert check_cost_plan(clean, stated_total=110, required_categories=["capex", "contingency"]) == []
