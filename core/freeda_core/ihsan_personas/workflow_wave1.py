"""The wave-1 remainder — deal structure, deal register, project plans,
partner tracker, deal files, capital raising, and the CoS vetting skill.

The disciplines: stage moves are gated on CEO decisions and stage
requirements; partner originals are never edited; vetting outcomes are
Cleared or stopped, with evidence — and a payment to an unvetted payee
stops, full stop.
"""
from __future__ import annotations

from typing import Any

from .payments import VETTING_CHECKS, VettingRecord

CONFIDENTIAL = "confidential"

PROSPECT_STAGES = ("Prospect", "In conversation", "Proposal sent", "Committed", "Received")


class HandlerError(ValueError):
    pass


def deal_structure_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.deal-structure-term-analysis: the fixed term list as a table,
    compared with standard positions and prior deals, risks noted."""
    terms = inputs.get("terms") or {}
    standard = inputs.get("standard positions") or {}
    rows = []
    off_market = []
    for name in ("equity", "contributions", "valuation", "governance", "distributions",
                 "information rights", "transfer", "exit"):
            value = terms.get(name, "not specified")
            rows.append({"term": name, "value": value})
            if name in standard and value != "not specified" and value != standard[name]:
                off_market.append({"term": name, "offered": value, "standard": standard[name]})
    return {"outputs": [
        {"name": "term summary table", "type": "table", "classification": CONFIDENTIAL,
         "rows": rows,
         "missing_terms": [r["term"] for r in rows if r["value"] == "not specified"]},
        {"name": "term risk note", "type": "draft-document", "classification": CONFIDENTIAL,
         "off_market_terms": off_market,
         "jurisdiction_note": str(inputs.get("jurisdiction note") or ""),
         "holding_company_recommendation": str(inputs.get("holding company") or "")}],
        "record_writes": [], "external_actions": [], "escalations": []}


def deal_register_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.deal-register-pipeline-reporting: the register's fixed columns; a
    stage move happens only after a CEO decision and only when the stage's
    requirements are met — the handler refuses otherwise."""
    deal = inputs.get("deal") or {}
    move = inputs.get("stage move") or {}
    if move:
        if not move.get("ceo decision"):
            raise HandlerError("stages move only after a CEO decision — never on progress alone")
        unmet = [r for r in (move.get("requirements") or []) if not r.get("met")]
        if unmet:
            raise HandlerError(
                f"stage requirements unmet: {[r.get('what') for r in unmet]} — the deal does not move")
    columns = ("id", "name", "sector", "country", "source", "date", "stage", "owner",
               "next step", "next step date", "ask", "ihsan share", "partner share")
    row = {c: deal.get(c, "") for c in columns}
    today = str(inputs.get("today") or "")
    stalled = []
    for d in (inputs.get("deals") or []):
        last = str(d.get("last movement") or "")
        if last and today:
            from datetime import date
            try:
                days = (date.fromisoformat(today) - date.fromisoformat(last)).days
            except ValueError:
                continue
            if days >= 14:
                stalled.append({"deal": d.get("name", ""), "days": days,
                                "who holds it": d.get("holder", "")})
    return {"outputs": [
        {"name": "deal register update", "type": "register-update", "classification": CONFIDENTIAL,
         "row": row},
        {"name": "weekly pipeline report", "type": "report", "classification": CONFIDENTIAL,
         "by_stage": inputs.get("pipeline by stage") or {},
         "stalled": stalled,
         "stalled_note": "no movement for 14 days or more — in the report every week until it moves" if stalled else ""}],
        "record_writes": [], "external_actions": [], "escalations": []}


def project_plan_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.project-plan-deal-tracking: workstreams with owners and dependencies;
    the 100-day activation plan; slippage flagged early with a proposed fix."""
    workstreams = inputs.get("workstreams") or []
    slipped = [w for w in workstreams if w.get("behind")]
    for w in slipped:
        if not w.get("proposed fix"):
            w["proposed fix"] = "not yet proposed — needed before the weekly report"
    hundred_day = inputs.get("100-day milestones") or []
    return {"outputs": [
        {"name": "project plan", "type": "plan", "classification": CONFIDENTIAL,
         "workstreams": workstreams},
        {"name": "100-day plan", "type": "plan", "classification": CONFIDENTIAL,
         "milestones": hundred_day},
        {"name": "weekly status report", "type": "report", "classification": CONFIDENTIAL,
         "slipped": slipped,
         "note": "slippage is flagged early, with a fix — never just reported"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def partner_tracker_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.partner-coinvestor-tracker: the relationship record plus screening
    results — a partner without screening is flagged, not just noted."""
    partner = inputs.get("partner") or {}
    screening = inputs.get("screening results") or []
    record = {
        "organisation": partner.get("organisation", ""),
        "people": partner.get("people", []),
        "sector": partner.get("sector", ""), "country": partner.get("country", ""),
        "relationship history": partner.get("history", []),
        "current deals": partner.get("current deals", []),
        "screening": screening,
    }
    escalations = [] if screening else [
        {"code": "unscreened-partner", "detail": "relationship activity without screening on file"}]
    return {"outputs": [
        {"name": "partner/co-investor tracker update", "type": "tracker", "classification": CONFIDENTIAL,
         "record": record},
        {"name": "short background note", "type": "draft-document", "classification": CONFIDENTIAL,
         "text": str(inputs.get("background") or "")}],
        "record_writes": [], "external_actions": [], "escalations": escalations}


def deal_files_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.deal-files-records: standard names; partner originals unchanged —
    working copies are separate files, never edits."""
    documents = inputs.get("documents") or []
    rows = []
    for d in documents:
        if d.get("is partner original") and d.get("modified"):
            raise HandlerError("partner originals are never edited — save a working copy instead")
        rows.append({"folder": d.get("deal", ""), "standard name": d.get("standard name", ""),
                     "working copy": bool(d.get("is partner original"))})
    return {"outputs": [
        {"name": "indexed deal folder", "type": "index", "classification": CONFIDENTIAL,
         "documents": rows,
         "decision record current": bool(inputs.get("decision record current"))}],
        "record_writes": [], "external_actions": [], "escalations": []}


def capital_raising_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.capital-raising: prospects by the five stages; pledges against
    received; every funder report owed tracked by due date."""
    prospects = inputs.get("prospects") or []
    for p in prospects:
        if p.get("stage") not in PROSPECT_STAGES:
            raise HandlerError(f"'{p.get('stage')}' is not a prospect stage — the five are fixed")
    by_stage: dict[str, int] = {}
    for p in prospects:
        by_stage[p["stage"]] = by_stage.get(p["stage"], 0) + 1
    pledges = inputs.get("pledges") or []
    pledged = sum(p.get("amount", 0) for p in pledges)
    received = sum(p.get("received", 0) for p in pledges)
    reports = inputs.get("funder reports") or []
    overdue = [r for r in reports if r.get("overdue")]
    return {"outputs": [
        {"name": "capital raising overview", "type": "report", "classification": CONFIDENTIAL,
         "by_stage": by_stage, "pledged": pledged, "received": received,
         "outstanding": pledged - received},
        {"name": "prospects tracker", "type": "tracker", "classification": CONFIDENTIAL,
         "prospects": prospects},
        {"name": "funder reporting tracker", "type": "tracker", "classification": CONFIDENTIAL,
         "reports": reports, "overdue": overdue}],
        "record_writes": [], "external_actions": [], "escalations": [
            {"code": "funder-report-overdue", "detail": f"{len(overdue)} reports overdue"}] if overdue else []}


def vetting_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.vetting: the checks for the entity kind, exactly per category;
    outcome is Cleared or stopped, with evidence; sharia questions referred;
    and the operational consequence: payments stop for unvetted payees."""
    entity = str(inputs.get("entity") or "")
    kind = str(inputs.get("entity kind") or "")
    if kind not in VETTING_CHECKS:
        raise HandlerError(f"'{kind}' is not a vettable category — the categories are fixed")
    checks_passed = tuple(inputs.get("checks passed") or ())
    evidence = inputs.get("evidence") or {}
    required = VETTING_CHECKS[kind]
    missing = [c for c in required if c not in checks_passed]
    outcome = "cleared" if not missing else "stopped"
    record = VettingRecord(entity=entity, kind=kind, checks_passed=checks_passed,
                           cleared_on=inputs.get("today") or __import__("datetime").date.today())
    sharia_referral = bool(inputs.get("possible sharia concern"))
    escalations = []
    if sharia_referral:
        escalations.append({"code": "sharia-referral",
                            "detail": "business may not be sharia-compliant — referred to Sharia reviews"})
    if outcome == "stopped":
        escalations.append({"code": "vetting-stopped",
                            "detail": f"missing checks: {missing}; no vetting, no payment"})
    return {"outputs": [
        {"name": "vetting outcome with evidence", "type": "vetting-outcome", "classification": CONFIDENTIAL,
         "entity": entity, "kind": kind, "outcome": outcome,
         "missing_checks": missing, "evidence": evidence,
         "note": "cleared or stopped — there is no 'partially vetted'"},
        {"name": "vetting register", "type": "register-update", "classification": CONFIDENTIAL,
         "record": {"entity": entity, "kind": kind, "checks_passed": list(checks_passed),
                    "cleared_on": record.cleared_on.isoformat(), "outcome": outcome}}],
        "record_writes": [], "external_actions": [], "escalations": escalations}


def register_handlers(engine: Any) -> None:
    engine.register("ia.deal-structure-term-analysis", deal_structure_handler)
    engine.register("ia.deal-register-pipeline-reporting", deal_register_handler)
    engine.register("ia.project-plan-deal-tracking", project_plan_handler)
    engine.register("ia.partner-coinvestor-tracker", partner_tracker_handler)
    engine.register("ia.deal-files-records", deal_files_handler)
    engine.register("ia.capital-raising", capital_raising_handler)
    engine.register("cos.vetting", vetting_handler)
