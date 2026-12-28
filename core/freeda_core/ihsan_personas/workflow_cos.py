"""CoS skills, first batch — board pack, minutes/decision log, registers,
advisor management.

The disciplines that make these Ihsan rather than generic drafting: papers
are checked against each other before the pack goes out (a pack whose
figures disagree is a finding, not a pack); every decision carries its date,
reasoning and the documents relied on; register updates cite source
evidence; advisor fees are tracked against estimates with overruns flagged.
"""
from __future__ import annotations

from typing import Any

from .surfaces.pack import PACK_ORDER

CONFIDENTIAL = "confidential"


def board_pack_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.board-pack-board-meetings: agenda drafted from open decisions and
    the decision log; papers chased; the pack assembled in the fixed order;
    figures cross-checked — disagreement is reported, never averaged away."""
    papers = inputs.get("papers") or []
    by_key = {p.get("paper"): p for p in papers if isinstance(p, dict)}
    missing = [key for key in PACK_ORDER if key not in by_key]
    late = [p.get("paper") for p in papers if isinstance(p, dict) and p.get("late")]
    decisions_requested = inputs.get("decisions requested") or []
    # cross-check: the same figure in two papers must agree
    figures = inputs.get("key figures") or {}
    disagreements = []
    seen: dict[str, Any] = {}
    for paper, values in figures.items():
        for name, value in values.items():
            if name in seen and seen[name][1] != value:
                disagreements.append({"figure": name, "papers": [seen[name][0], paper],
                                      "values": [seen[name][1], value]})
            else:
                seen[name] = (paper, value)
    agenda = inputs.get("open decisions") or []
    return {"outputs": [
        {"name": "complete board pack seven days before meeting", "type": "board-pack",
         "classification": CONFIDENTIAL,
         "agenda_draft": agenda,
         "pack_order": list(PACK_ORDER),
         "papers_present": list(by_key), "missing_papers": missing, "late_papers": late,
         "decisions_requested": decisions_requested,
         "figure_disagreements": disagreements,
         "note": "disagreements are reported to the CEO — never reconciled silently"}],
        "record_writes": [], "external_actions": [], "escalations": [
            {"code": "pack-incomplete", "detail": f"{len(missing)} papers missing"}] if missing else []}


def minutes_decision_log_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.minutes-resolutions-decision-log: minutes drafted; resolutions in
    the form each company and jurisdiction requires; every decision recorded
    with date, reasoning and the documents it relied on."""
    decisions = []
    for d in (inputs.get("decisions") or []):
        decisions.append({
            "what": d.get("what", ""),
            "date": str(d.get("date", "")),
            "reasoning": d.get("reasoning", ""),
            "documents_relied_on": d.get("documents", []),
            "complete": bool(d.get("reasoning") and d.get("documents")),
        })
    incomplete = [d["what"] for d in decisions if not d["complete"]]
    jurisdiction = str(inputs.get("jurisdiction") or "")
    return {"outputs": [
        {"name": "draft minutes", "type": "draft-document", "classification": CONFIDENTIAL,
         "text": str(inputs.get("minutes draft") or "")},
        {"name": "draft resolutions", "type": "draft-document", "classification": CONFIDENTIAL,
         "jurisdiction": jurisdiction,
         "note": "the form follows the company's jurisdiction — never a generic resolution"},
        {"name": "decision log update", "type": "log", "classification": CONFIDENTIAL,
         "decisions": decisions,
         "incomplete_records": incomplete,
         "note": "a decision without reasoning or documents is not yet a record"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def group_registers_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.group-registers: every update cites its source evidence; contract
    dates feed the compliance calendar; registers are append-only — updates
    are new entries, never rewrites."""
    updates = inputs.get("updates") or []
    rows = []
    unsourced = []
    for u in updates:
        entry = {"register": u.get("register", ""), "what": u.get("what", ""),
                 "source_evidence": u.get("source", ""), "kind": "new-entry"}
        rows.append(entry)
        if not u.get("source"):
            unsourced.append(u.get("what", ""))
    renewal_dates = [u.get("renewal date") for u in updates if u.get("renewal date")]
    return {"outputs": [
        {"name": "current group registers", "type": "register-update", "classification": CONFIDENTIAL,
         "entries": rows, "unsourced_entries": unsourced,
         "renewal_dates_to_compliance_calendar": renewal_dates,
         "note": "append-only: every update is a new entry with its evidence"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def advisor_management_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.advisor-consultant-management: terms of reference drafted (the IA
    is consulted for deal and field work); a fee estimate before work starts;
    billing tracked against it — overruns and slippage flagged."""
    matters = inputs.get("matters") or []
    rows, flags = [], []
    for m in matters:
        estimate = m.get("fee estimate")
        billed = m.get("fees billed", 0)
        row = {"advisor": m.get("advisor", ""), "matter": m.get("matter", ""),
               "has_terms_of_reference": bool(m.get("terms of reference")),
               "fee_estimate": estimate, "fees_billed": billed,
               "deadline": str(m.get("deadline", "")), "status": m.get("status", "")}
        rows.append(row)
        if estimate and billed > estimate:
            flags.append({"code": "fee-overrun", "advisor": m.get("advisor", ""),
                          "detail": f"billed {billed} against an estimate of {estimate}"})
        if m.get("deadline slipped"):
            flags.append({"code": "deadline-slippage", "advisor": m.get("advisor", "")})
        if not m.get("terms of reference"):
            flags.append({"code": "no-terms-of-reference", "advisor": m.get("advisor", ""),
                          "detail": "no work without terms of reference and a fee estimate"})
    return {"outputs": [
        {"name": "advisor register and matter tracker", "type": "tracker", "classification": CONFIDENTIAL,
         "matters": rows},
        {"name": "quarterly advisor cost report", "type": "report", "classification": CONFIDENTIAL,
         "total_billed": sum(m.get("fees billed", 0) for m in matters),
         "overruns": [f for f in flags if f["code"] == "fee-overrun"]}],
        "record_writes": [], "external_actions": [], "escalations": flags}


def register_handlers(engine: Any) -> None:
    engine.register("cos.board-pack-board-meetings", board_pack_handler)
    engine.register("cos.minutes-resolutions-decision-log", minutes_decision_log_handler)
    engine.register("cos.group-registers", group_registers_handler)
    engine.register("cos.advisor-consultant-management", advisor_management_handler)
