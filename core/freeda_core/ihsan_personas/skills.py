"""Executable offline skill engine over the controlled Ihsan skill inventory."""
from __future__ import annotations

import json
from typing import Any, Callable

from .audit import AuditJournal, digest
from .authority import Approval, AuthorityService
from .controlbook import Controlbook
from .integrations import MockIntegrationPlane
from .personas import PersonaActivation, PersonaRuntime
from .registers import RegisterStore
from .safety import deterministic_flags, highest_classification
from .route_binding import ReleaseGate

SkillHandler = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]

_DOMAIN_WORDS = {
    "investment": ("investment", "deal", "opportunity", "pipeline", "fisheries", "real estate",
                   "livestock", "water", "sector"),
    "governance": ("governance", "legal", "compliance", "contract", "board", "restructure",
                   "policy", "entity"),
    "finance": ("finance", "financial", "cfo", "model", "budget", "erp"),
}


def _input_text(inputs: dict[str, Any]) -> str:
    return json.dumps(inputs, sort_keys=True, default=str).lower()


def _consultation_applies(when: str, inputs: dict[str, Any]) -> bool:
    """Small deterministic gate for the inventory's conditional consultation text."""
    text = _input_text(inputs)
    condition = str(when or "").lower()
    if not condition:
        return True
    domains: list[str] = []
    if any(word in condition for word in ("investment", "deal", "sector")):
        domains.append("investment")
    if any(word in condition for word in ("legal", "governance", "compliance", "structure")):
        domains.append("governance")
    if any(word in condition for word in ("financial", "finance", "tax", "cfo")):
        domains.append("finance")
    if not domains:
        return True
    return any(word in text for domain in domains for word in _DOMAIN_WORDS[domain])


class SkillEngine:
    """Execute registered deterministic handlers inside persona/authority controls."""

    def __init__(self, controlbook: Controlbook, personas: PersonaRuntime,
                 authority: AuthorityService, registers: RegisterStore,
                 plane: MockIntegrationPlane, audit: AuditJournal | None = None):
        self.controlbook = controlbook
        self.personas = personas
        self.authority = authority
        self.registers = registers
        self.plane = plane
        self.audit = audit
        self.handlers: dict[str, SkillHandler] = {}

    def register(self, skill_id: str, handler: SkillHandler) -> None:
        if skill_id not in self.controlbook.skills:
            raise KeyError(f"unknown skill {skill_id}")
        self.handlers[skill_id] = handler

    def _validate_inputs(self, skill: dict[str, Any], inputs: dict[str, Any]) -> list[str]:
        missing: list[str] = []
        for row in skill.get("inputs") or []:
            name = str(row.get("name") or "")
            if row.get("required") and inputs.get(name) in (None, ""):
                missing.append(name)
        return missing

    def _consultations(self, skill: dict[str, Any], activation: PersonaActivation,
                       inputs: dict[str, Any], responses: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        consultations: list[dict[str, Any]] = []
        missing: list[str] = []
        for row in skill.get("consultations") or []:
            target = str(row.get("consult") or row.get("persona") or "")
            required = bool(row.get("required"))
            when = str(row.get("when") or "")
            if not required and target not in responses:
                continue
            if not _consultation_applies(when, inputs) and target not in responses:
                continue
            supplied = responses.get(target)
            if supplied is not None:
                contribution = supplied.get("contribution") if isinstance(supplied, dict) else str(supplied)
                consultations.append({
                    "consult": target,
                    "status": "completed",
                    "internal": target in self.controlbook.personas,
                    "contribution": str(contribution or ""),
                    "evidence": "supplied-review",
                    "when": when,
                })
                continue
            result = self.personas.consult(
                activation, target, topic=skill.get("name", skill["id"]),
                context_refs=[str(name) for name in inputs],
            )
            result["when"] = when
            consultations.append(result)
            if required and result.get("status") != "completed":
                missing.append(target)
        return consultations, missing

    def _write_records(self, activation: PersonaActivation,
                       writes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        refs: list[dict[str, Any]] = []
        delegated: list[dict[str, Any]] = []
        errors: list[str] = []
        for item in writes:
            rid = str(item.get("register") or "")
            row = dict(item.get("row") or {})
            try:
                definition = self.registers.definition(rid)
                owner = str(definition.get("owner_persona") or "")
                if owner == activation.persona_id:
                    written = self.registers.write(
                        rid, activation.persona_id, row,
                        source_refs=list(item.get("source_refs") or []),
                    )
                    refs.append({"register": rid, "key": written.get(self.registers._key_field(definition), ""),
                                 "version": written.get("_version"), "writer": activation.persona_id})
                else:
                    delegated.append(self.registers.delegate_write(rid, activation.persona_id, row))
            except Exception as exc:  # noqa: BLE001 - returned as an execution finding
                errors.append(f"{rid}: {type(exc).__name__}: {exc}")
        return refs, delegated, errors

    def _approval_for(self, approval: Approval | dict[str, Approval] | None,
                      action: str) -> Approval | None:
        if isinstance(approval, dict):
            row = approval.get(action)
            return row if isinstance(row, Approval) else None
        return approval if isinstance(approval, Approval) else None

    def _external_actions(self, activation: PersonaActivation,
                          rows: list[dict[str, Any]],
                          approval: Approval | dict[str, Approval] | None) -> tuple[list[dict[str, Any]], list[str]]:
        results: list[dict[str, Any]] = []
        problems: list[str] = []
        gate = ReleaseGate()
        for row in rows:
            action = str(row.get("action") or "")
            artifact = row.get("artifact")
            operation = str(row.get("operation") or "")
            args = dict(row.get("arguments") or {})
            artifact_kind = str(row.get("artifact_kind") or "")
            route_instance = row.get("route_instance")

            def execute() -> Any:
                method = getattr(self.plane, operation)
                return method(**args)

            # A routed artifact can never escape on a single approval: its whole
            # controlled route must be complete for the exact artifact hash.
            if artifact_kind:
                token = self._approval_for(approval, action)
                allowed, reason = gate.check(
                    artifact_kind, artifact, route_instance=route_instance,
                    single_approval_valid=bool(token and artifact is not None
                                               and token.valid_for(artifact)))
                if not allowed:
                    results.append({"action": action, "artifact_hash": digest(artifact) if artifact is not None else "",
                                    "decision": {"allowed": False, "outcome": f"release-gate: {reason}"},
                                    "artifact_kind": artifact_kind})
                    problems.append(f"{action}: release-gate: {reason}")
                    continue

            token = self._approval_for(approval, action)
            decision, result = self.authority.run(
                action, execute, external=True, artifact=artifact, approval=token,
                actor="ceo", persona=activation.persona_id,
            )
            item = {"action": action, "decision": decision.as_dict(),
                    "artifact_hash": digest(artifact) if artifact is not None else ""}
            if decision.allowed:
                item["result"] = result
            else:
                problems.append(f"{action}: {decision.outcome}")
            results.append(item)
        return results, problems

    def execute(self, skill_id: str, inputs: dict[str, Any], *,
                activation: PersonaActivation,
                approval: Approval | dict[str, Approval] | None = None,
                consultation_responses: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one skill and return a provenance-complete output envelope."""
        try:
            skill = self.controlbook.skills[skill_id]
        except KeyError as exc:
            raise KeyError(f"unknown skill {skill_id}") from exc
        if str(skill.get("owner_persona")) != activation.persona_id:
            raise PermissionError(
                f"{activation.persona_id} cannot lead {skill_id}; owner is {skill.get('owner_persona')}")
        inputs = dict(inputs or {})
        missing_inputs = self._validate_inputs(skill, inputs)
        responses = dict(consultation_responses or {})
        consultations, missing_consultations = self._consultations(
            skill, activation, inputs, responses)
        base: dict[str, Any] = {
            "skill_id": skill_id,
            "skill_version": skill.get("version"),
            "owner_persona": activation.persona_id,
            "persona_version": activation.version,
            "consultations": consultations,
            "missing_consultations": missing_consultations,
            "missing_inputs": missing_inputs,
            "record_refs": [],
            "delegated_record_updates": [],
            "external_actions": [],
            "escalations": deterministic_flags(_input_text(inputs)),
            "outputs": [],
        }
        if missing_inputs:
            base["status"] = "incomplete"
            base["reason"] = "missing required inputs"
            base["consulted_line"] = self.personas.consulted_line(consultations)
            return base
        handler = self.handlers.get(skill_id)
        if handler is None:
            base["status"] = "unimplemented"
            base["reason"] = "no offline prototype handler registered"
            base["consulted_line"] = self.personas.consulted_line(consultations)
            return base

        context = {
            "skill": skill,
            "activation": activation,
            "consultations": consultations,
            "plane": self.plane,
            "engine": self,
        }
        try:
            result = dict(handler(inputs, context) or {})
        except Exception as exc:  # noqa: BLE001 - an execution failure is audited
            result = {"errors": [f"{type(exc).__name__}: {exc}"], "outputs": []}
        record_refs, delegated, record_errors = self._write_records(
            activation, list(result.get("record_writes") or []))
        external_actions, external_problems = self._external_actions(
            activation, list(result.get("external_actions") or []), approval)
        outputs = list(result.get("outputs") or [])
        escalations = list(base["escalations"]) + list(result.get("escalations") or [])
        errors = list(result.get("errors") or []) + record_errors
        problems = external_problems + record_errors
        if missing_consultations:
            status = "incomplete"
        elif any(row["decision"]["outcome"] == "refused" for row in external_actions):
            status = "refused"
        elif any(row["decision"]["outcome"] in {"held", "declined"} for row in external_actions):
            status = "held"
        elif errors:
            status = "incomplete"
        else:
            status = "complete"
        consulted_line = self.personas.consulted_line(consultations)
        for output in outputs:
            if isinstance(output, dict) and isinstance(output.get("text"), str):
                output["text"] = self.personas.finish_text(output["text"], consultations)
        labels = [str(output.get("classification") or "confidential")
                  for output in outputs if isinstance(output, dict)]
        envelope = {
            **base,
            "status": status,
            "outputs": outputs,
            "record_refs": record_refs,
            "delegated_record_updates": delegated,
            "external_actions": external_actions,
            "escalations": escalations,
            "errors": errors,
            "approval": dict(skill.get("approval") or {}),
            "classification": highest_classification(labels or [skill.get("id", "confidential")]),
            "consulted_line": consulted_line,
            "output_hash": digest({"skill": skill_id, "outputs": outputs,
                                   "consultations": consultations, "status": status}),
        }
        if problems:
            envelope["problems"] = problems
        if self.audit is not None:
            row = self.audit.append(
                "skill_executed",
                persona=activation.persona_id,
                persona_version=activation.version,
                skill=skill_id,
                skill_version=skill.get("version"),
                status=status,
                input_refs=sorted(inputs),
                output_hash=envelope["output_hash"],
                consulted=[row.get("consult") for row in consultations],
                missing_consultations=missing_consultations,
                record_writes=len(record_refs),
                delegated_record_writes=len(delegated),
                escalations=[row.get("code") for row in escalations],
            )
            envelope["audit_event_hash"] = row.get("hash")
        return envelope
