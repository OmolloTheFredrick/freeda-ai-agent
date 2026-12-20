"""Versioned persona activation and internal consultation runtime."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .audit import AuditJournal, digest
from .controlbook import Controlbook, consultation_target


@dataclass(frozen=True)
class PersonaActivation:
    """One task-scoped persona activation.

    ``effective_records`` is an intersection: principal permissions, mode/task
    grant and the persona's owned/readable behavioural scope. The persona can
    narrow access, never widen it.
    """

    persona_id: str
    display_name: str
    version: str
    mode: str
    model_tier: str
    effective_records: frozenset[str]
    instruction_hash: str
    definition: dict[str, Any]

    def can_read_record(self, register_id: str) -> bool:
        return register_id in self.effective_records

    def owns_record(self, register_id: str) -> bool:
        return register_id in set(self.definition.get("owned_records") or [])


class PersonaRuntime:
    """Load persona configuration, activate it per task and log consultations."""

    def __init__(self, controlbook: Controlbook, audit: AuditJournal | None = None):
        self.controlbook = controlbook
        self.audit = audit

    def definition(self, persona_id: str) -> dict[str, Any]:
        try:
            return self.controlbook.personas[persona_id]
        except KeyError as exc:
            raise KeyError(f"unknown persona {persona_id}") from exc

    def activate(self, persona_id: str, *, mode: str,
                 principal_permissions: Iterable[str],
                 task_grant: Iterable[str] | None = None) -> PersonaActivation:
        """Activate one persona inside the principal/mode/task boundary."""
        definition = self.definition(persona_id)
        mode = str(mode or "").strip().lower()
        compatible = set(definition.get("compatible_modes") or [])
        if mode not in compatible:
            raise PermissionError(f"{persona_id} is not compatible with mode {mode}")
        principal = {str(item) for item in principal_permissions}
        grant = principal if task_grant is None else {str(item) for item in task_grant}
        persona_scope = set(definition.get("owned_records") or []) | set(
            definition.get("readable_records") or [])
        effective = principal & grant & persona_scope
        packet = {
            "id": persona_id,
            "version": definition.get("version"),
            "core_instructions": definition.get("core_instructions"),
            "style_rules": definition.get("style_rules"),
            "output_conventions": definition.get("output_conventions"),
        }
        activation = PersonaActivation(
            persona_id=persona_id,
            display_name=str(definition.get("display_name") or persona_id),
            version=str(definition.get("version") or ""),
            mode=mode,
            model_tier=str(definition.get("default_model_tier") or "main"),
            effective_records=frozenset(effective),
            instruction_hash=digest(packet),
            definition=definition,
        )
        if self.audit is not None:
            self.audit.append(
                "persona_activated",
                persona=persona_id,
                version=activation.version,
                mode=mode,
                model_tier=activation.model_tier,
                instruction_hash=activation.instruction_hash,
                effective_record_count=len(effective),
            )
        return activation

    def consult(self, lead: PersonaActivation, target: str, *, topic: str,
                context_refs: list[str] | None = None,
                responder: Callable[[str, str], str] | None = None) -> dict[str, Any]:
        """Internal persona-to-persona consultation, with minimum explicit context.

        External advisors are never contacted here. A target outside the three
        personas returns ``approval-required`` and must be supplied as evidence by
        the workflow before the output can be complete.
        """
        target = str(target or "")
        refs = list(context_refs or [])
        internal = target in self.controlbook.personas
        if not internal:
            result = {"consult": target, "status": "approval-required", "internal": False,
                      "contribution": "", "context_refs": refs}
        else:
            contribution = responder(target, topic) if responder else (
                f"{self.definition(target).get('display_name', target)} reviewed {topic}"
            )
            result = {"consult": target, "status": "completed", "internal": True,
                      "contribution": contribution, "context_refs": refs}
        if self.audit is not None:
            self.audit.append(
                "persona_consultation",
                lead_persona=lead.persona_id,
                consultant=target,
                internal=internal,
                status=result["status"],
                topic=str(topic or ""),
                context_ref_count=len(refs),
            )
        return result

    @staticmethod
    def consulted_line(consultations: list[dict[str, Any]]) -> str:
        """The mandatory final provenance line for a multi-persona output."""
        if not consultations:
            return "Consulted: none"
        parts: list[str] = []
        for row in consultations:
            name = str(row.get("consult") or "")
            if row.get("status") != "completed":
                name += " (pending)"
            parts.append(name)
        return "Consulted: " + "; ".join(parts)

    def finish_text(self, text: str, consultations: list[dict[str, Any]]) -> str:
        """Append the consultation line exactly once at the end of a text output."""
        line = self.consulted_line(consultations)
        body = str(text or "").rstrip()
        if body.endswith(line):
            return body
        return body + ("\n\n" if body else "") + line
