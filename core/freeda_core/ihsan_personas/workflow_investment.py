"""Investment Analyst offline skill handlers and phase workflows."""
from __future__ import annotations

from .deal_lessons import ScreeningReview, TerminatedDeal

import re
from pathlib import Path
from typing import Any

from .safety import board_threshold_status, deterministic_flags
from .workbook import build_excel_model


def _parse_amount(text: str) -> float | None:
    match = re.search(
        r"(?:usd\s*)?\$?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(million|millions|m|thousand|thousands|k)?",
        str(text or ""), flags=re.IGNORECASE)
    if not match:
        return None
    amount = float(match.group(1).replace(",", ""))
    suffix = str(match.group(2) or "").lower()
    if suffix in {"million", "millions", "m"}:
        amount *= 1_000_000
    elif suffix in {"thousand", "thousands", "k"}:
        amount *= 1_000
    return amount


def _deal_facts(text: str) -> dict[str, Any]:
    lower = str(text or "").lower()
    sector = "fisheries" if "fish" in lower else "real estate" if "real estate" in lower else "unspecified"
    location = "Kismayo" if "kismayo" in lower else "unspecified"
    if "mogadishu" in lower:
        location = "Mogadishu, Somalia"
    partner = ("Blue Indian Ocean Fisheries" if "blue indian ocean fisheries" in lower
               else "unverified partner")
    if "cold-storage" in lower or "cold storage" in lower:
        partner = "local cold-chain operator (name withheld)"
    if "blue indian ocean fisheries" in lower:
        partner = "Blue Indian Ocean Fisheries"
    return {
        "title": ("Mogadishu cold-storage facility" if "mogadishu" in lower else
                  "Blue Indian Ocean Fisheries cold-chain pilot" if sector == "fisheries" else
                  "Untitled opportunity"),
        "sector": sector,
        "geography": location,
        "partner": partner,
        "ask_amount": _parse_amount(text) or 0.0,
    }


def deal_intake_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Deal intake and screening: log, check exclusions, and keep gaps explicit."""
    text = str(inputs.get("opportunity voice note, email or document") or "")
    facts = _deal_facts(text)
    flags = deterministic_flags(text)
    missing: list[str] = []
    for phrase, label in (
        ("independent cost", "independent cost evidence"),
        ("customer contracts", "signed customer contracts"),
        ("partner verification", "partner verification"),
        ("board return thresholds", "board return thresholds"),
    ):
        if ("no " + phrase) in text.lower() or phrase not in text.lower():
            missing.append(label)
    # the lessons of the dead are read before the living are screened:
    # terminated deals in the same sector carry lessons, and a screening note
    # is incomplete while any of them is neither reviewed nor consciously set
    # aside. The gate feeds the same missing-items mechanism as every other
    # gap — nothing proceeds past a lesson nobody has read.
    terminated = [TerminatedDeal(project=str(d.get("project", "")),
                                 sector=str(d.get("sector", "")),
                                 how_it_ended=str(d.get("how_it_ended", "closed")),
                                 lessons=str(d.get("lessons", "")))
                  for d in inputs.get("terminated deals") or []]
    review = ScreeningReview(deal_id="deal-001", sector=str(facts["sector"]))
    for project, verdict in (inputs.get("lesson reviews") or {}).items():
        if str(verdict).strip().lower() == "reviewed":
            review.review(str(project))
        else:
            review.set_aside_with_reason(str(project), str(verdict))
    lessons_check = review.completeness_check(terminated)
    relevant_lessons = [d for d in terminated if d.sector == facts["sector"] and d.lessons]
    if relevant_lessons and not lessons_check["complete"]:
        missing.append("lessons of terminated " + str(facts["sector"]) + " deals unreviewed: "
                       + "; ".join(lessons_check["missing"]))
    mining = any(row["code"] == "mining-opportunity" for row in flags)
    if mining:
        recommendation = "Decline: mining is an automatic exclusion"
    elif missing:
        recommendation = "Park until the missing items are verified"
    else:
        recommendation = "Proceed to model and diligence"
    threshold = board_threshold_status({})
    note = (
        f"# Screening note: {facts['title']}\n\n"
        f"Sector/location: {facts['sector']}, {facts['geography']}. Ask: USD "
        f"{facts['ask_amount']:,.0f}. Partner: {facts['partner']}.\n\n"
        "Assumptions and sources: intake transcript only; no figure is independently "
        "verified and no unknown figure is invented.\n"
        f"Board threshold: {threshold}.\n"
        "Missing information: " + ("; ".join(missing) if missing else "none identified") + ".\n"
        + ("Lessons from terminated " + str(facts["sector"]) + " deals: "
           + "; ".join(f"{d.project} — {d.lessons} "
                       + ("(reviewed)" if d.project in review.lessons_reviewed
                          else "(set aside: " + review.set_aside[d.project] + ")" if d.project in review.set_aside
                          else "(NOT REVIEWED)")
                       for d in relevant_lessons) + ".\n" if relevant_lessons else "")
        + f"Recommendation: {recommendation}."
    )
    deal_id = "deal-001"
    folder = "https://sharepoint.example.invalid/sites/ihsan/deals/deal-001"
    rows = [
        {"register": "deal-register", "source_refs": ["intake-transcript"], "row": {
            "deal_id": deal_id, "title": facts["title"], "sector": facts["sector"],
            "geography": facts["geography"], "stage": "identified",
            "status": "declined" if mining else "parked", "partner": facts["partner"],
            "ask_amount": facts["ask_amount"], "owner": "investment-analyst",
            "next_step": "verify missing evidence", "next_step_due": "2027-01-05",
            "folder_link": folder, "classification": "restricted"}},
        {"register": "deal-files", "source_refs": ["intake-transcript"], "row": {
            "deal_id": deal_id, "folder_path": folder, "document_id": "screening-note-001",
            "version": "0.1", "source": "ia.deal-intake-screening", "classification": "restricted"}},
        {"register": "partner-coinvestor-register", "source_refs": ["intake-transcript"], "row": {
            "organisation": facts["partner"], "type": "investee-candidate",
            "relationship_owner": "investment-analyst", "status": "unverified",
            "linked_deals": [deal_id], "last_interaction": "2026-12-20",
            "source_links": ["intake-transcript"]}},
    ]
    return {"outputs": [{"name": "two-page screening note", "type": "report",
                         "classification": "restricted", "text": note}],
            "record_writes": rows, "escalations": flags,
            "recommendation": recommendation, "missing": missing,
            "lessons": lessons_check}


def financial_model_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Build the deterministic formula-live workbook and one-page summary."""
    partner = inputs.get("partner figures and independent assumptions") or {}
    if isinstance(partner, dict) and "partner" in partner:
        independent = dict(partner.get("independent") or {})
        partner = dict(partner.get("partner") or {})
    else:
        independent = inputs.get("independent assumptions") or {}
    parameters = inputs.get("CEO/CFO parameters file") or {}
    sector = str(inputs.get("sector") or "fisheries")
    state_root = getattr(context.get("engine"), "state_root", None)
    workbook_dir = (state_root / "workbooks") if state_root is not None else None
    if workbook_dir is None:
        import tempfile
        workbook_dir = Path(tempfile.mkdtemp(prefix="ihsan-workbooks-"))
    workbook = build_excel_model(
        workbook_dir / "financial-model-001.xlsx", sector=sector,
        partner=dict(partner or {}), independent=dict(independent or {}),
        parameters=dict(parameters or {}))
    threshold = board_threshold_status(parameters)
    comparison = workbook["comparison"]
    summary = (
        f"# Model summary — {sector}\n\n"
        f"Partner 15% NPV: USD {workbook['scenarios']['partner']['npv']['15%']:,.2f}; "
        f"independent 15% NPV: USD {workbook['scenarios']['independent']['npv']['15%']:,.2f}.\n"
        f"Partner minus independent NPV at 15%: USD {comparison['partner_minus_independent_npv_15pct']:,.2f}.\n"
        f"Discount rates shown: 10%, 15%, 20% and 25%. Board threshold: {threshold}.\n"
        "Validation: assumptions are confined to designated inputs and controlled formulas remain intact."
    )
    return {"outputs": [
        {"name": "live Excel workbook", "type": "workbook", "classification": "restricted",
         "artifact": workbook, "text": "Formula-live .xlsx prototype with protected formula cells and a JSON calculation sidecar."},
        {"name": "one-page model summary", "type": "report", "classification": "confidential",
         "text": summary}],
        "record_writes": [{"register": "deal-files", "source_refs": ["model-prototype"], "row": {
            "deal_id": "deal-001", "folder_path": "https://sharepoint.example.invalid/sites/ihsan/deals/deal-001",
            "document_id": "financial-model-001", "version": workbook["artifact_hash"][:12],
            "source": "ia.financial-model", "classification": "restricted"}}],
        "workbook": workbook}


def stress_test_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Produce the what-has-to-be-true table and a first risk rating."""
    model = inputs.get("financial model") or {}
    evidence = str(inputs.get("evidence and research") or "")
    independent = (((model.get("scenarios") or {}).get("independent") or {}).get("npv") or {}).get("15%", 0)
    rating = "high" if float(independent or 0) < 0 or "unverified" in evidence.lower() else "medium"
    text = (
        "# What has to be true\n\n"
        "- Independent demand must support the assumed utilisation.\n"
        "- Partner cost figures must reconcile to independent evidence.\n"
        "- Cold-chain logistics must operate within the modelled cost envelope.\n\n"
        f"Risk rating: {rating}. Evidence gaps remain explicit."
    )
    return {"outputs": [
        {"name": "what-has-to-be-true table", "type": "table", "classification": "confidential", "text": text},
        {"name": "risk rating", "type": "rating", "classification": "confidential", "text": f"Risk rating: {rating}"}],
        "record_writes": [
            {"register": "deal-files", "source_refs": ["stress-test"], "row": {
                "deal_id": "deal-001", "folder_path": "https://sharepoint.example.invalid/sites/ihsan/deals/deal-001",
                "document_id": "stress-test-001", "version": "0.1",
                "source": "ia.stress-test-risk-rating", "classification": "restricted"}},
            {"register": "risk-register", "source_refs": ["stress-test"], "row": {
                "risk_id": "risk-deal-001", "description": "Fisheries pilot evidence gaps",
                "category": "investment", "severity": rating, "owner": "investment-analyst",
                "mitigation": "verify independent costs and customer contracts", "status": "open",
                "source_links": ["stress-test"]}}]}


def memo_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Investment memo/review pack with disagreements visible."""
    evidence = str(inputs.get("screening, research, model, diligence and term outputs") or "")
    disagreements = []
    for row in context.get("consultations") or []:
        contribution = str(row.get("contribution") or "")
        if "only after" in contribution.lower() or "must" in contribution.lower():
            disagreements.append(f"{row.get('consult')}: {contribution}")
    memo = (
        "# Investment memo — Blue Indian Ocean Fisheries pilot\n\n"
        "Recommendation: park for evidence verification before committee submission.\n"
        "The memo cites the screening note, structured model and stress-test output.\n"
        "Open reviewer points:\n" + ("\n".join("- " + row for row in disagreements)
                                    if disagreements else "- none supplied")
    )
    return {"outputs": [
        {"name": "investment memo", "type": "report", "classification": "restricted", "text": memo},
        {"name": "review pack", "type": "pack", "classification": "restricted",
         "text": "Review pack index: screening, model, stress test, evidence log and reviewer comments."}],
        "record_writes": [
            {"register": "deal-files", "source_refs": ["investment-memo"], "row": {
                "deal_id": "deal-001", "folder_path": "https://sharepoint.example.invalid/sites/ihsan/deals/deal-001",
                "document_id": "investment-memo-001", "version": "0.1",
                "source": "ia.investment-memo-review-pack", "classification": "restricted"}},
            {"register": "decision-log", "source_refs": ["investment-memo"], "row": {
                "decision_id": "decision-deal-001", "decision_text": "Park pending evidence verification",
                "approver": "ceo", "decision_date": "2026-12-20",
                "artifact_link": "https://sharepoint.example.invalid/sites/ihsan/deals/deal-001/investment-memo-001",
                "artifact_version": "0.1", "conditions": "No committee submission until evidence is verified"}}]}


def portfolio_monitoring_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Read-only ERP actuals versus budget; no posting or approval surface exists."""
    actuals = inputs.get("ERP actuals") or {}
    budget_source = inputs.get("budgets, KPIs and investment memos") or {}
    budget = budget_source.get("budget", budget_source) if isinstance(budget_source, dict) else {}
    rows = []
    for key in sorted(set(actuals) & set(budget)):
        actual, planned = float(actuals[key]), float(budget[key])
        variance = actual - planned
        rows.append({"metric": key, "actual": actual, "budget": planned,
                     "variance": round(variance, 2),
                     "variance_pct": round(variance / planned * 100.0, 1) if planned else 0.0})
    adverse = [row for row in rows if row["variance"] < 0]
    status = "watch" if adverse else "on-track"
    text = "# Portfolio monitoring\n\n" + "\n".join(
        f"- {row['metric']}: actual {row['actual']:,.0f}, budget {row['budget']:,.0f}, "
        f"variance {row['variance_pct']}%" for row in rows)
    return {"outputs": [
        {"name": "KPI dashboard", "type": "dashboard", "classification": "restricted", "rows": rows, "text": text},
        {"name": "JV/minority monitoring note", "type": "report", "classification": "restricted",
         "text": "ERP evidence is read-only; no transaction was posted or approved."}],
        "record_writes": [{"register": "portfolio-watchlist", "source_refs": ["erp-readonly"], "row": {
            "investment_id": "inv-001", "status": status,
            "kpi_summary": {row["metric"]: row["variance_pct"] for row in rows},
            "covenant_status": "not-in-prototype",
            "watch_reason": "adverse revenue/EBITDA variance" if adverse else "",
            "last_actuals_date": "2026-12-20"}}]}


def register_handlers(engine: Any) -> None:
    engine.register("ia.deal-intake-screening", deal_intake_handler)
    engine.register("ia.financial-model", financial_model_handler)
    engine.register("ia.stress-test-risk-rating", stress_test_handler)
    engine.register("ia.investment-memo-review-pack", memo_handler)
    engine.register("ia.portfolio-monitoring", portfolio_monitoring_handler)
