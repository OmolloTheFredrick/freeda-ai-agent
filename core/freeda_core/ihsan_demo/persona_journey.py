"""Offline three-persona journey over the existing synthetic Ihsan demo fixtures."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .. import paths
from ..ihsan_personas import PrototypeContext
from ..ihsan_personas.audit import digest
from . import fixtures as demo_fixtures


def _project_text(deal: dict[str, Any], source: dict[str, Any]) -> str:
    economics = deal.get("headline_economics") or {}
    missing = "; ".join(str(item) for item in deal.get("missing") or [])
    proposal = "\n".join(str(item) for item in (
        source.get("body"),
        f"Proposed structure: {deal.get('structure')}",
        f"Steady-state revenue: USD {economics.get('revenue_usd', 780000):,} (partner claim).",
        f"Steady-state operating costs: USD {economics.get('costs_usd', 510000):,} (partner claim).",
        f"Partner-stated payback: {economics.get('payback_years', 4.5)} years.",
        f"Partner-stated IRR: {economics.get('irr', '18-22% (base case)')}.",
        "Capacity assumption: 70% by end of year two; not independently verified.",
        f"Open evidence gaps: {missing}.",
        "No board return threshold set.",
    ) if item)
    return proposal


def _event(result: dict[str, Any], index: int) -> dict[str, Any]:
    """Keep journey metadata useful while excluding raw inputs and output bodies."""
    outputs = result.get("outputs") or []
    return {
        "event_id": f"journey-{index:02d}",
        "persona_id": result.get("owner_persona"),
        "persona_version": result.get("persona_version"),
        "skill_id": result.get("skill_id"),
        "skill_version": result.get("skill_version"),
        "status": result.get("status"),
        "input_refs": result.get("input_refs") or [],
        "input_hashes": result.get("input_hashes") or {},
        "output_refs": [{
            "name": row.get("name"),
            "classification": row.get("classification") or result.get("classification"),
            "artifact_hash": digest(row.get("text") or row.get("artifact") or row.get("name") or ""),
        } for row in outputs if isinstance(row, dict)],
        "consultations": [{
            "persona_id": row.get("consult"),
            "status": row.get("status"),
            "internal": row.get("internal"),
            "context_refs": row.get("context_refs") or [],
            "contribution": row.get("contribution") or "",
        } for row in result.get("consultations") or []],
        "missing_consultations": result.get("missing_consultations") or [],
        "approval_state": (
            "held" if any(row.get("decision", {}).get("outcome") == "held"
                          for row in result.get("external_actions") or []) else
            "refused" if any(row.get("decision", {}).get("outcome") == "refused"
                              for row in result.get("external_actions") or []) else
            "not-requested"
        ),
        "classification": result.get("classification"),
        "escalations": [row.get("code") for row in result.get("escalations") or []],
        "output_hash": result.get("output_hash"),
    }


def run(context: PrototypeContext) -> dict[str, Any]:
    """Run the default synthetic Mogadishu journey inside the supplied temp root."""
    deal = demo_fixtures.DEAL
    mail = next(row for row in demo_fixtures.INBOX if row.get("id") == "mail-2")
    request = (
        "Synthetic CEO voice-note transcript: screen the Mogadishu cold-storage deal, "
        "identify legal, structure and compliance questions, and prepare an internal "
        "follow-up checklist for missing evidence. Do not contact anyone or send anything."
    )
    project_text = _project_text(deal, mail)
    events: list[dict[str, Any]] = []

    ea = context.activate("executive-assistant", mode="voice")
    intake = context.engine.execute(
        "ea.voice-note-to-action",
        {"voice note audio": request, "name glossary": {}},
        activation=ea,
        consultation_responses={
            "investment-analyst": {"contribution": "Assigned the opportunity screen; source is the synthetic deal dossier."},
            "chief-of-staff": {"contribution": "Flagged structure/governance review as part of the brief."},
        },
    )
    intake["input_refs"] = ["synthetic-ceo-voice-note", "deal-cold-storage"]
    intake["input_hashes"] = {"synthetic-ceo-voice-note": digest(request)}
    events.append(_event(intake, len(events) + 1))

    analyst = context.activate("investment-analyst", mode="work")
    screen = context.engine.execute(
        "ia.deal-intake-screening",
        {"opportunity voice note, email or document": project_text,
         "partner and contact details": {"organisation": deal.get("partner")}},
        activation=analyst,
        consultation_responses={
            "chief-of-staff": {"contribution": "Structure, title and legal/tax evidence require a Chief of Staff first view; no conclusion supplied."},
        },
    )
    screen["input_refs"] = ["deal-cold-storage", "mail-2-partner-proposal"]
    screen["input_hashes"] = {"deal-cold-storage": digest(deal), "mail-2-partner-proposal": digest(mail)}
    events.append(_event(screen, len(events) + 1))

    chief = context.activate("chief-of-staff", mode="work")
    project_context = (
        f"Project: {deal['title']} ({deal['id']}); sector: {deal['sector']}; "
        f"location: {deal['location']}; proposed structure: {deal['structure']}. "
        "All values are synthetic demo fixture data. No signed agreement, land title, "
        "jurisdiction analysis, board threshold or reserved-matter determination is supplied. "
        "Prepare questions only; do not make a legal/tax conclusion or contact anyone."
    )
    counsel = context.engine.execute(
        "cos.legal-needs-advisor-briefs",
        {"deal, company or legal question context": project_context,
         "existing advisor coverage": "No synthetic or real advisor coverage supplied."},
        activation=chief,
        consultation_responses={
            "investment-analyst": {"contribution": "The proposed structure and evidence gaps are from the unverified synthetic deal dossier."},
            "executive-assistant": {"contribution": "Internal follow-up logistics can be prepared; no recipient has been contacted."},
        },
    )
    counsel["input_refs"] = ["deal-cold-storage", "synthetic-advisor-coverage-none"]
    counsel["input_hashes"] = {"deal-cold-storage": digest(deal)}
    events.append(_event(counsel, len(events) + 1))

    followup = {
        "status": "prepared-internally",
        "items": [
            "Investment Analyst: verify independent costs, offtake, partner statements and energy costs.",
            "Chief of Staff: identify title, legal/tax structure, approvals and reserved-matter questions.",
        ],
        "external_contact": "not made",
    }

    summary = {
        "lead_persona": "investment-analyst",
        "project_ref": deal["id"],
        "recommendation": "Park pending verification",
        "decision_owner": "human",
        "input_refs": ["deal-cold-storage", "persona-screening", "persona-governance-brief"],
        "open_items": list(deal.get("missing") or []) + [
            "Board return threshold remains unset",
            "Qualified legal/tax review and reserved-matter assessment remain pending",
            "No external advisor review was supplied or requested",
        ],
        "pending_external_reviews": ["qualified legal/tax counsel", "CFO", "Sharia reviewer"],
        "source_labels": {
            "project_record": "synthetic-demo-fixture",
            "partner_proposal": "synthetic-partner-claims-unverified",
            "model_inputs": "not supplied; no model result presented",
        },
        "consulted": ["executive-assistant", "chief-of-staff"],
    }
    payload = {
        "schema_version": 1,
        "scenario_id": "ihsan-persona-mogadishu-cold-storage-v1",
        "status": "incomplete",
        "boundary": "offline synthetic fixture; no live model or external actions",
        "project": {
            "id": deal["id"], "title": deal["title"], "sector": deal["sector"],
            "location": deal["location"], "ask_usd": deal["ask_usd"],
            "structure": deal["structure"], "classification": deal["classification"],
            "partner_claims": {
                "revenue_usd": 780000, "operating_costs_usd": 510000,
                "payback_years": 4.5, "irr": "18-22%", "utilization": "70% by year two",
                "label": "synthetic partner claims; unverified",
            },
            "open_evidence": list(deal.get("missing") or []),
            "board_return_threshold": "unset; do not infer",
        },
        "timeline": events,
        "outputs": {
            "intake": intake,
            "screening": screen,
            "governance_advisor_brief": counsel,
            "internal_followup": followup,
            "combined_summary": summary,
        },
        "approvals": [{"action": "contact_advisor", "status": "not-requested; draft remains internal"}],
        "audit": context.audit.verify(),
    }
    paths.write_private(
        context.state_root / "journey.json",
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n")
    return payload


def run_in_demo_root(demo_root: Path | str) -> dict[str, Any]:
    """Build the persona state beneath a caller-supplied disposable demo root."""
    root = Path(demo_root).resolve()
    if Path(demo_root).is_symlink():
        raise ValueError("demo root must not be a symlink")
    persona_root = root / "persona-state"
    if persona_root.is_symlink():
        raise ValueError("persona state root must not be a symlink")
    resolved_persona_root = persona_root.resolve()
    if root not in resolved_persona_root.parents or resolved_persona_root != root / "persona-state":
        raise ValueError("persona state must remain under the demo root")
    if persona_root.exists():
        shutil.rmtree(persona_root)
    paths.ensure_private_dir(persona_root)
    paths.ensure_private_dir(persona_root / "audit")
    paths.ensure_private_dir(persona_root / "registers")
    context = PrototypeContext.build(persona_root)
    context.audit.path.chmod(0o600)
    return run(context)
