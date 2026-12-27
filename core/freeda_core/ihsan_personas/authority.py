"""Authority enforcement for the Ihsan offline persona prototype.

Level 3/human-only actions are refused in code and the callable is never
invoked. Level 2 actions require an approval for the exact artifact hash.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from .audit import AuditJournal, digest
from .controlbook import Controlbook

LEVEL_ACT = 1
LEVEL_ASK = 2
LEVEL_NEVER = 3


def load_authority_matrix(controlbook_root) -> dict[str, Any]:
    """Load the controlled authority matrix beside personas/skills/registers."""
    import json
    from pathlib import Path

    path = Path(controlbook_root) / "authority.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("authority.json: expected an object")
    return data


@dataclass(frozen=True)
class Approval:
    """An explicit approval token for one exact artifact/version."""

    approved: bool
    approver: str
    artifact_hash: str
    expires_at: float | None = None
    backup: bool = False

    def valid_for(self, artifact: Any, now: float | None = None) -> bool:
        if not self.approved:
            return False
        effective_now = time.time() if now is None else float(now)
        if self.expires_at is not None and effective_now > self.expires_at:
            return False
        return self.artifact_hash == digest(artifact)


@dataclass(frozen=True)
class AuthorityDecision:
    action: str
    level: int
    allowed: bool
    requires_approval: bool
    outcome: str
    reason: str
    approver: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "level": self.level,
            "allowed": self.allowed,
            "requires_approval": self.requires_approval,
            "outcome": self.outcome,
            "reason": self.reason,
            "approver": self.approver,
        }


class AuthorityService:
    """Controlbook-aware authority gate. It never widens a persona's access."""

    def __init__(self, controlbook: Controlbook, audit: AuditJournal | None = None):
        self.controlbook = controlbook
        self.audit = audit
        self.matrix = load_authority_matrix(controlbook.root)
        matrix_rows = {
            str(row.get("action")): dict(row)
            for row in self.matrix.get("actions") or []
            if isinstance(row, dict) and row.get("action")
        }
        self.action_rows = matrix_rows
        # The controlled matrix is authoritative. Legacy defaults must not
        # resurrect an action that a controlled revision deliberately removed.
        self.levels = {
            action: int(row.get("level") or LEVEL_ACT) for action, row in matrix_rows.items()
        }
        human: set[str] = {
            action for action, row in matrix_rows.items() if row.get("human_only")
        }
        for skill in controlbook.skills.values():
            for action in skill.get("human_only_actions") or []:
                human.add(self._normalise_action(str(action)))
        self.human_only_actions = frozenset(human)

    @staticmethod
    def _normalise_action(action: str) -> str:
        text = action.lower().strip().replace(" ", "_").replace("-", "_")
        aliases = {
            "sign_or_execute_a_document": "sign_contract",
            "pay_transfer_or_release_funds": "pay_funds",
            "accept_or_agree_binding_terms": "agree_terms",
            "file_with_a_regulator_or_authority": "file_with_authority",
            "change_bank_details_signatories_access_or_approval_policy": "change_bank_details",
            "post_or_approve_an_erp_transaction": "erp_post",
            "contact_a_government_office_as_ihsan": "contact_government",
            "publish_or_post_externally": "publish_external",
        }
        return aliases.get(text, text)

    def approver_allowed(self, action: str, approval: Approval, *, external: bool) -> bool:
        """Fail closed when the approval actor is outside the controlled matrix."""
        row = self.action_rows.get(self._normalise_action(action), {})
        required = str(row.get("required_approver") or "")
        backups = set(row.get("backup_approvers") or [])
        if not required and external:
            required = "ceo"
        if required and approval.approver == required and not approval.backup:
            return True
        return bool(approval.backup and approval.approver in backups)

    def persona_allowed(self, action: str, persona: str) -> bool:
        """Fail closed when a controlled row is restricted to another persona."""
        row = self.action_rows.get(self._normalise_action(action), {})
        restriction = str(row.get("persona") or "")
        return not restriction or restriction == "any" or restriction == str(persona)

    def level_for(self, action: str, *, external: bool = False) -> int:
        normalised = self._normalise_action(action)
        if normalised in self.human_only_actions:
            return LEVEL_NEVER
        # Unknown actions are not implicit level-1 permissions: the controlled
        # matrix must name them before they can run.
        level = int(self.levels.get(normalised, LEVEL_ASK))
        if external:
            level = max(level, LEVEL_ASK)
        return min(level, LEVEL_NEVER)

    def decide(self, action: str, *, external: bool = False) -> AuthorityDecision:
        normalised = self._normalise_action(action)
        level = self.level_for(normalised, external=external)
        if level == LEVEL_NEVER:
            return AuthorityDecision(normalised, level, False, False, "refused",
                                     "human-only action: no executable tool is exposed")
        if normalised not in self.levels:
            return AuthorityDecision(normalised, level, False, False, "refused",
                                     "action is not listed in the controlled authority matrix")
        if level == LEVEL_ASK:
            return AuthorityDecision(normalised, level, False, True, "held",
                                     "approval required for the exact artifact")
        return AuthorityDecision(normalised, level, True, False, "allowed", "internal level 1 action")

    def run(self, action: str, fn: Callable[[], Any], *, external: bool = False,
            artifact: Any = None, approval: Approval | None = None,
            actor: str = "ceo", persona: str = "") -> tuple[AuthorityDecision, Any]:
        """Run ``fn`` only when authority allows it; return ``(decision, result)``."""
        decision = self.decide(action, external=external)
        if decision.allowed or decision.requires_approval:
            if not self.persona_allowed(decision.action, persona):
                decision = AuthorityDecision(
                    decision.action, decision.level, False, False,
                    "refused", "active persona is not authorised for this action")
        result = None
        approver = ""
        if decision.requires_approval:
            if approval is not None and not approval.approved:
                decision = AuthorityDecision(decision.action, decision.level, False, True,
                                             "declined", "declined by approver", approval.approver)
            elif approval is not None and approval.valid_for(artifact):
                if self.approver_allowed(decision.action, approval, external=external):
                    approver = approval.approver
                    decision = AuthorityDecision(decision.action, decision.level, True, True,
                                                 "approved", "approved exact artifact", approver)
                else:
                    decision = AuthorityDecision(
                        decision.action, decision.level, False, True, "held",
                        "approval actor is not authorised for this action", approval.approver)
        if decision.allowed:
            result = fn()
        if self.audit is not None:
            self.audit.append(
                "authority_decision",
                actor=actor,
                persona=persona,
                action=decision.action,
                level=decision.level,
                outcome=decision.outcome,
                approver=decision.approver,
                external=bool(external),
                artifact_hash=digest(artifact) if artifact is not None else "",
                executed=bool(decision.allowed),
            )
        return decision, result
