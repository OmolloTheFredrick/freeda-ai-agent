"""IA skills wave 1, second batch — concept note, market research, business
plan/feasibility, due diligence, partner-claims review.

Each handler follows its controlled steps in `controlbook/skills.json`. The
shared discipline (W1.7b): every figure that enters an output carries its
source, date and reliability — a number without provenance never ships.
Evidence is always separated from assumptions; what needs local confirmation
is said so. Drafts that leave Ihsan are approval-gated by the engine, never
sent by the handler.
"""
from __future__ import annotations

from typing import Any

from freeda_core.ihsan_personas.safety import deterministic_flags

CONFIDENTIAL = "confidential"


def sourced_figure(value: Any, source: str, date: str, reliability: str,
                   needs_local_confirmation: bool = False) -> dict[str, Any]:
    """A number with its provenance — the quality standard as a data shape."""
    if reliability not in ("high", "medium", "low"):
        raise ValueError("reliability is high, medium or low — there is no fourth grade")
    if not source:
        raise ValueError("a figure without a source never enters an output")
    return {"value": value, "source": source, "date": date, "reliability": reliability,
            "needs_local_confirmation": needs_local_confirmation}


def split_evidence_assumptions(rows: list[dict[str, Any]]) -> dict[str, list]:
    """Every claim is evidence (it has a source) or assumption (it does not).
    Nothing is both; nothing is neither."""
    evidence, assumptions = [], []
    for row in rows:
        (evidence if row.get("source") else assumptions).append(row)
    return {"evidence": evidence, "assumptions": assumptions}


def concept_note_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.concept-note: an early write-up with evidence separated from
    assumptions, closing with risks, next steps and what is needed to decide."""
    brief = str(inputs.get("idea or opportunity brief") or "")
    evidence_rows = inputs.get("evidence") or []
    assumption_rows = inputs.get("assumptions") or []
    split = split_evidence_assumptions(
        list(evidence_rows) + list(assumption_rows))
    sections = {name: str(inputs.get(name) or "") for name in (
        "opportunity", "timing", "market", "business model", "structure",
        "partners", "indicative investment and returns")}
    text = "# Concept note\n\n" + "\n".join(
        f"## {name.capitalize()}\n{body or 'not yet written'}" for name, body in sections.items())
    text += f"\n\n## Brief\n{brief}"
    return {"outputs": [
        {"name": "three-to-five-page concept note", "type": "draft-document",
         "classification": CONFIDENTIAL,
         "text": text,
         "evidence": split["evidence"], "assumptions": split["assumptions"],
         "risks": inputs.get("risks") or [],
         "next_steps": inputs.get("next steps") or [],
         "needed_to_decide": inputs.get("needed to decide") or []}],
        "record_writes": [], "external_actions": [], "escalations": []}


def market_research_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.market-sector-research: top-down and bottom-up sizing, a sources
    table where every figure carries source/date/reliability, and desk
    evidence separated from facts needing local confirmation."""
    figures = [sourced_figure(**f) for f in (inputs.get("figures") or [])]
    desk = [f for f in figures if f["reliability"] in ("high", "medium")]
    needs_local = [f for f in figures if f.get("needs_local_confirmation")]
    top_down = inputs.get("top-down estimate") or {}
    bottom_up = inputs.get("bottom-up estimate") or {}
    text = ("# Market and sector research\n\n"
            f"## Market size\nTop-down: {top_down.get('value', 'not estimated')}\n"
            f"Bottom-up: {bottom_up.get('value', 'not estimated')}\n\n"
            "## Sources\n" + "\n".join(
                f"- {f['value']} ({f['source']}, {f['date']}, reliability: {f['reliability']})"
                for f in figures))
    return {"outputs": [
        {"name": "research note with sources table", "type": "draft-document",
         "classification": CONFIDENTIAL,
         "text": text, "figures": figures,
         "desk_evidence": desk, "needs_local_confirmation": needs_local,
         "model_assumption_inputs": [
             {"figure": f, "sheet": "assumptions"} for f in figures]}],
        "record_writes": [], "external_actions": [], "escalations": []}


def business_plan_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.business-plan-feasibility: the full section list; feasibility studies
    add go/no-go criteria and side-by-side options; assumptions and sources
    always attached."""
    feasibility = bool(inputs.get("feasibility study"))
    sections = ("executive summary", "market", "operations", "site", "technical",
                "staffing", "legal", "financial", "funding", "implementation")
    bodies = {name: str(inputs.get(name) or "not yet written") for name in sections}
    text = "# Business plan\n\n" if not feasibility else "# Feasibility study\n\n"
    text += "\n".join(f"## {name.capitalize()}\n{bodies[name]}" for name in sections)
    if feasibility:
        text += "\n## Go/no-go criteria\n" + "\n".join(
            f"- {c}" for c in (inputs.get("go/no-go criteria") or ["not yet set"]))
        text += "\n## Options compared\n" + "\n".join(
            f"- {o}" for o in (inputs.get("options") or ["not yet compared"]))
    assumptions = inputs.get("assumptions") or []
    unsourced = [a for a in assumptions if not a.get("source")]
    return {"outputs": [
        {"name": "business plan or feasibility study", "type": "draft-document",
         "classification": CONFIDENTIAL,
         "text": text, "assumptions": assumptions,
         "unsourced_assumptions": unsourced,   # surfaced, never silently shipped
         "risks": inputs.get("risks") or [],
         "community_effect": str(inputs.get("community effect") or "")}],
        "record_writes": [], "external_actions": [], "escalations": []}


def due_diligence_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.due-diligence: deal-type checklist plus sector playbook; document
    request is a draft — sending is Level 2 and never happens here; findings
    recorded by area, severity and source."""
    deal_type = str(inputs.get("deal type") or "equity")
    sector = str(inputs.get("sector") or "")
    documents = inputs.get("documents received") or []
    requested = inputs.get("documents requested") or []
    gaps = [d for d in requested if d not in {r.get("name") for r in documents if isinstance(r, dict)}]
    findings = []
    for f in (inputs.get("findings") or []):
        findings.append({"area": f.get("area", ""), "severity": f.get("severity", ""),
                         "source": f.get("source", ""), "what": f.get("what", "")})
    escalations = []
    for document in documents:
        if not isinstance(document, dict):
            continue
        for flag in deterministic_flags(str(document.get("content", ""))):
            escalations.append({**flag, "document": document.get("name", "")})
            findings.append({"area": "document scan", "severity": flag["severity"],
                             "source": document.get("name", ""), "what": flag["code"]})
    text = (f"# Due diligence — {deal_type} ({sector or 'no sector playbook'})\n\n"
            "## Gaps\n" + "\n".join(f"- {g}" for g in gaps) +
            "\n\n## Findings\n" + "\n".join(
                f"- [{f['severity']}] {f['area']}: {f['what']} ({f['source']})" for f in findings))
    return {"outputs": [
        {"name": "due diligence tracker", "type": "tracker", "classification": CONFIDENTIAL,
         "checklist": f"{deal_type}-checklist", "sector_playbook": sector,
         "requested": requested, "received": [d.get("name") for d in documents if isinstance(d, dict)],
         "gaps": gaps, "chase_schedule": {"first": "2-3 working days", "second": "4-5 working days",
                                        "then": "escalate"}},
        {"name": "findings report with recommendation", "type": "draft-document",
         "classification": CONFIDENTIAL, "text": text, "findings": findings,
         "recommendation": str(inputs.get("recommendation") or "not yet formed")},
        {"name": "document request draft", "type": "draft-email", "classification": CONFIDENTIAL,
         "text": str(inputs.get("cover email") or ""),
         "note": "sending is Level 2 — this draft waits for approval"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def partner_claims_review_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.partner-claims-third-party-review: arithmetic re-checked, assumptions
    compared with independent data, optimism and missing pieces named, the
    partner's incentives stated, questions listed."""
    arithmetic = inputs.get("arithmetic check") or {}
    assumptions = inputs.get("partner assumptions") or []
    independent = inputs.get("independent data") or {}
    divergent = [a for a in assumptions
                 if a.get("claim") in independent and independent[a["claim"]] != a.get("value")]
    missing = [c for c in independent if c not in {a.get("claim") for a in assumptions}]
    questions = list(inputs.get("questions") or [])
    for a in divergent:
        questions.append(f"why does {a['claim']} differ from the independent figure?")
    text = ("# Partner claims review\n\n"
            f"## Arithmetic\n{'rebuilt and correct' if arithmetic.get('correct') else 'discrepancies found'}\n"
            "## Optimistic or divergent assumptions\n" + "\n".join(
                f"- {a['claim']}: partner says {a.get('value')}, independent data says {independent[a['claim']]}"
                for a in divergent) +
            "\n## Missing\n" + "\n".join(f"- {m}" for m in missing) +
            f"\n## What the partner gains\n{inputs.get('partner gains') or 'not yet analysed'}")
    return {"outputs": [
        {"name": "review note with questions", "type": "draft-document",
         "classification": CONFIDENTIAL, "text": text,
         "arithmetic_correct": bool(arithmetic.get("correct")),
         "divergent_assumptions": divergent, "missing_assumptions": missing,
         "questions": questions},
        {"name": "question/data request draft", "type": "draft-email",
         "classification": CONFIDENTIAL, "questions": questions,
         "note": "sending is Level 2 — this draft waits for approval"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def register_handlers(engine: Any) -> None:
    engine.register("ia.concept-note", concept_note_handler)
    engine.register("ia.market-sector-research", market_research_handler)
    engine.register("ia.business-plan-feasibility", business_plan_handler)
    engine.register("ia.due-diligence", due_diligence_handler)
    engine.register("ia.partner-claims-third-party-review", partner_claims_review_handler)
