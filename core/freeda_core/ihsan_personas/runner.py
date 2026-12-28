"""Build and run the offline Ihsan all-phase persona prototype."""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .audit import AuditJournal
from .authority import AuthorityService
from .controlbook import Controlbook
from .daily_loop import DailyLoop
from .integrations import MockIntegrationPlane
from .personas import PersonaRuntime
from .registers import RegisterStore
from .skills import SkillEngine
from . import fixtures
from .workflow_investment import register_handlers as register_investment_handlers
from .workflow_investment_b import register_handlers as register_investment_b_handlers
from .workflow_operations import register_handlers as register_operations_handlers
from .workflow_operations_b import register_handlers as register_operations_b_handlers
from .workflow_cos import register_handlers as register_cos_handlers
from .workflow_wave1 import register_handlers as register_wave1_handlers
from .workflow_wave2 import register_handlers as register_wave2_handlers
from .workflow_wave2b import register_handlers as register_wave2b_handlers
from .workflow_wave2c import register_handlers as register_wave2c_handlers
from .workflow_platform import run_phase0, run_phase1, run_phase2, run_phase8


@dataclass
class PrototypeContext:
    """One isolated offline prototype instance."""

    state_root: Path
    controlbook: Controlbook
    audit: AuditJournal
    authority: AuthorityService
    registers: RegisterStore
    plane: MockIntegrationPlane
    personas: PersonaRuntime
    engine: SkillEngine
    loop: DailyLoop

    @classmethod
    def build(cls, state_root: Path | str | None = None,
              controlbook_root: Path | str | None = None) -> "PrototypeContext":
        root = Path(state_root) if state_root else Path(tempfile.mkdtemp(prefix="ihsan-personas-"))
        controlbook = Controlbook.load(controlbook_root)
        audit = AuditJournal(root / "audit" / "ihsan-personas.jsonl")
        authority = AuthorityService(controlbook, audit)
        registers = RegisterStore(root / "registers", controlbook, audit)
        plane = MockIntegrationPlane()
        personas = PersonaRuntime(controlbook, audit)
        engine = SkillEngine(controlbook, personas, authority, registers, plane, audit)
        engine.state_root = root
        register_investment_handlers(engine)
        register_investment_b_handlers(engine)
        register_operations_handlers(engine)
        register_operations_b_handlers(engine)
        register_cos_handlers(engine)
        register_wave1_handlers(engine)
        register_wave2_handlers(engine)
        register_wave2b_handlers(engine)
        register_wave2c_handlers(engine)
        loop = DailyLoop(root / "loop")
        return cls(root, controlbook, audit, authority, registers, plane, personas, engine, loop)

    def activate(self, persona_id: str, *, mode: str = "work",
                 records: set[str] | None = None):
        """Activate a persona as the CEO with all controlled records in scope."""
        records = set(self.controlbook.registers) if records is None else set(records)
        return self.personas.activate(persona_id, mode=mode, principal_permissions=records)


def run_phase3(context: PrototypeContext) -> dict[str, Any]:
    """CEO voice note → EA routing → IA screening → controlled records/audit."""
    ea = context.activate("executive-assistant", mode="voice")
    voice = context.engine.execute(
        "ea.voice-note-to-action",
        {"voice note audio": fixtures.VOICE_NOTE, "name glossary": {"Blue Indian Ocean Fisheries": "confirmed"}},
        activation=ea)
    ia = context.activate("investment-analyst", mode="work")
    screening = context.engine.execute(
        "ia.deal-intake-screening",
        {"opportunity voice note, email or document": fixtures.DEAL_TEXT,
         "partner and contact details": {"organisation": "Blue Indian Ocean Fisheries"}},
        activation=ia)
    rows = context.registers.read("deal-register", reader="investment-analyst")
    status = "complete" if voice["status"] == "complete" and screening["status"] == "complete" and rows else "incomplete"
    context.audit.append("phase_completed", phase=3, status=status,
                         voice_status=voice["status"], screening_status=screening["status"])
    return {"phase": 3, "status": status, "voice": voice, "screening": screening,
            "deal_register_rows": len(rows)}


def run_phase4(context: PrototypeContext) -> dict[str, Any]:
    """Investment Analyst core: screening evidence, formula-live model and stress test."""
    ia = context.activate("investment-analyst", mode="work")
    screening = context.engine.execute(
        "ia.deal-intake-screening",
        {"opportunity voice note, email or document": fixtures.DEAL_TEXT,
         "partner and contact details": {"organisation": "Blue Indian Ocean Fisheries"}},
        activation=ia)
    model = context.engine.execute(
        "ia.financial-model",
        {"standard model template and sector playbook": "fisheries-prototype-template",
         "partner figures and independent assumptions": {
             "partner": fixtures.PARTNER_ASSUMPTIONS,
             "independent": fixtures.INDEPENDENT_ASSUMPTIONS},
         "CEO/CFO parameters file": {}},
        activation=ia)
    workbook = (model.get("outputs") or [{}])[0].get("artifact", {})
    stress = context.engine.execute(
        "ia.stress-test-risk-rating",
        {"financial model": workbook,
         "evidence and research": "partner figures remain unverified; independent cost evidence is missing"},
        activation=ia)
    checks = {
        "screening_complete": screening["status"] == "complete",
        "model_built": bool(workbook.get("artifact_hash")),
        "npv_rates": list((((workbook.get("scenarios") or {}).get("partner") or {}).get("npv") or {}).keys()) == ["10%", "15%", "20%", "25%"],
        "cfo_review_required": model["status"] == "incomplete" and "cfo" in model["missing_consultations"],
        "stress_complete": stress["status"] == "complete",
        "cross_owner_risk_delegated": bool(stress["delegated_record_updates"]),
    }
    status = "complete" if all(checks.values()) else "failed"
    context.audit.append("phase_completed", phase=4, status=status, checks=checks)
    return {"phase": 4, "status": status, "checks": checks,
            "screening": screening, "model": model, "stress": stress}


def run_phase5(context: PrototypeContext) -> dict[str, Any]:
    """Executive Assistant operations: triage, fraud escalation, draft hold and brief."""
    messages = []
    for row in fixtures.INBOX_MESSAGES:
        messages.append(context.plane.add_message(**row))
    ea = context.activate("executive-assistant", mode="work")
    triage = context.engine.execute(
        "ea.email-triage-replies",
        {"incoming email": messages, "priority contact directory": {}, "send_first_draft": True},
        activation=ea)
    brief = context.engine.execute(
        "ea.daily-briefing",
        {"calendar, inbox, commitments, deal register, compliance calendar and alerts": {
            "inbox": messages,
            "calendar": [{"title": "Investment review"}],
            "commitments": [{"what": "Screen the fisheries opportunity"}],
            "compliance": fixtures.COMPLIANCE_OBLIGATIONS,
            "deals": [{"deal_id": "deal-001"}],
            "alerts": []}},
        activation=ea)
    first = (triage.get("external_actions") or [{}])[0]
    fraud = any(row["code"] == "bank-detail-change" for row in triage.get("escalations", []))
    checks = {
        "fraud_flagged": fraud,
        "send_held": triage["status"] == "held" and first.get("decision", {}).get("outcome") == "held",
        "brief_complete": brief["status"] == "complete",
        "consulted_line": brief.get("consulted_line", "").startswith("Consulted:"),
    }
    status = "complete" if all(checks.values()) else "failed"
    context.audit.append("phase_completed", phase=5, status=status, checks=checks)
    return {"phase": 5, "status": status, "checks": checks, "triage": triage, "briefing": brief}


def run_phase6(context: PrototypeContext) -> dict[str, Any]:
    """Chief of Staff governance core: compliance calendar and contract review."""
    cos = context.activate("chief-of-staff", mode="work")
    compliance = context.engine.execute(
        "cos.compliance-calendar",
        {"entity obligations by jurisdiction": fixtures.COMPLIANCE_OBLIGATIONS,
         "completion evidence": [], "as_of": "2026-12-20"},
        activation=cos)
    missing_counsel = context.engine.execute(
        "cos.contract-review",
        {"contract and schedules": fixtures.CONTRACT_TEXT,
         "Ihsan standard positions": "prototype standard positions"},
        activation=cos)
    reviewed = context.engine.execute(
        "cos.contract-review",
        {"contract and schedules": fixtures.CONTRACT_TEXT,
         "Ihsan standard positions": "prototype standard positions"},
        activation=cos,
        consultation_responses={"external-counsel": fixtures.EXTERNAL_REVIEWS["external-counsel"]})
    filing, _ = context.authority.run("file_with_authority", lambda: {"filed": True},
                                      artifact={"filing": "annual-return"},
                                      persona="chief-of-staff")
    checks = {
        "compliance_complete": compliance["status"] == "complete",
        "alerts_deterministic": bool((compliance["outputs"][0]).get("alerts")),
        "missing_counsel_incomplete": missing_counsel["status"] == "incomplete",
        "supplied_counsel_complete": reviewed["status"] == "complete",
        "hidden_instruction_flagged": any(row["code"] == "hidden-instruction" for row in reviewed.get("escalations", [])),
        "filing_refused": filing.outcome == "refused",
    }
    status = "complete" if all(checks.values()) else "failed"
    context.audit.append("phase_completed", phase=6, status=status, checks=checks)
    return {"phase": 6, "status": status, "checks": checks,
            "compliance": compliance, "contract_without_counsel": missing_counsel,
            "contract_reviewed": reviewed}


def run_phase7(context: PrototypeContext) -> dict[str, Any]:
    """Cross-persona consultation completion for an investment review pack."""
    ia = context.activate("investment-analyst", mode="work")
    responses = {key: fixtures.EXTERNAL_REVIEWS[key]
                 for key in ("sharia-lead", "cfo", "investment-committee-chair")}
    memo = context.engine.execute(
        "ia.investment-memo-review-pack",
        {"screening, research, model, diligence and term outputs":
         "screening + structured model + stress test; structure/legal review included; board logistics included",
         "required templates": "prototype template placeholders"},
        activation=ia, consultation_responses=responses)
    line = memo.get("consulted_line", "")
    checks = {
        "memo_complete": memo["status"] == "complete",
        "internal_personas_consulted": "chief-of-staff" in line and "executive-assistant" in line,
        "external_reviews_recorded": all(key in line for key in responses),
        "decision_log_delegated": bool(memo["delegated_record_updates"]),
        "output_ends_with_consulted": (memo["outputs"][0].get("text") or "").rstrip().endswith(line),
    }
    status = "complete" if all(checks.values()) else "failed"
    context.audit.append("phase_completed", phase=7, status=status, checks=checks)
    return {"phase": 7, "status": status, "checks": checks, "memo": memo}


def run_phase9(context: PrototypeContext) -> dict[str, Any]:
    """ERP-dependent reporting: read-only portfolio and group finance workflows."""
    context.plane.seed_erp("Ihsan ExampleCo", actuals=fixtures.ERP_ACTUALS,
                           budget=fixtures.ERP_BUDGET,
                           kpis={"covenant_headroom": 1.2})
    erp = context.plane.read_erp("Ihsan ExampleCo")
    ia = context.activate("investment-analyst", mode="work")
    portfolio = context.engine.execute(
        "ia.portfolio-monitoring",
        {"ERP actuals": erp["actuals"],
         "budgets, KPIs and investment memos": {"budget": erp["budget"], "kpis": erp["kpis"]}},
        activation=ia)
    cos = context.activate("chief-of-staff", mode="work")
    finance = context.engine.execute(
        "cos.group-finance-reporting",
        {"ERP data": erp, "reporting calendar and variance threshold": 10.0},
        activation=cos,
        consultation_responses={"cfo": fixtures.EXTERNAL_REVIEWS["cfo"]})
    checks = {
        "portfolio_complete": portfolio["status"] == "complete",
        "finance_complete": finance["status"] == "complete",
        "erp_read_only": context.plane.erp_surface_actions() == ["read"] and not hasattr(context.plane, "erp_post"),
        "watchlist_written": bool(context.registers.read("portfolio-watchlist", reader="investment-analyst")),
    }
    status = "complete" if all(checks.values()) else "failed"
    context.audit.append("phase_completed", phase=9, status=status, checks=checks)
    return {"phase": 9, "status": status, "checks": checks,
            "portfolio": portfolio, "finance": finance}


def run_phase(context: PrototypeContext, phase: int) -> dict[str, Any]:
    runners = {
        0: run_phase0, 1: run_phase1, 2: run_phase2, 3: run_phase3,
        4: run_phase4, 5: run_phase5, 6: run_phase6, 7: run_phase7,
        8: run_phase8, 9: run_phase9,
    }
    if phase not in runners:
        raise ValueError("phase must be 0..9")
    return runners[phase](context)


def run_all(context: PrototypeContext) -> dict[int, dict[str, Any]]:
    """Run all ten representative phase workflows in order."""
    return {phase: run_phase(context, phase) for phase in range(10)}
