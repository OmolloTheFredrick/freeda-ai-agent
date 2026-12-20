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

_DEFAULT_LEVELS = {
    "read_internal_record": LEVEL_ACT,
    "draft_internal_output": LEVEL_ACT,
    "update_owned_register": LEVEL_ACT,
    "draft_email": LEVEL_ACT,
    "send_email": LEVEL_ASK,
    "share_document_outside": LEVEL_ASK,
    "submit_for_review": LEVEL_ASK,
    "book_travel": LEVEL_ASK,
    "change_calendar": LEVEL_ASK,
    "contact_external_advisor": LEVEL_ASK,
    "sign_contract": LEVEL_NEVER,
    "pay_funds": LEVEL_NEVER,
    "agree_terms": LEVEL_NEVER,
    "file_with_authority": LEVEL_NEVER,
    "change_bank_details": LEVEL_NEVER,
    "erp_post": LEVEL_NEVER,
    "erp_approve": LEVEL_NEVER,
    "change_access_policy": LEVEL_NEVER,
    "contact_government": LEVEL_NEVER,
    "publish_external": LEVEL_NEVER,
}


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
        if self.expires_at is not None and float(now or time.time()) > self.expires_at:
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

    def __init__(self, controlbook: Controlbook, audit: AuditJournal | None = None,
                 levels: dict[str, int] | None = None):
        self.controlbook = controlbook
        self.audit = audit
        self.levels = {**_DEFAULT_LEVELS, **dict(levels or {})}
        human: set[str] = set()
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

    def level_for(self, action: str, *, external: bool = False) -> int:
        normalised = self._normalise_action(action)
        if normalised in self.human_only_actions:
            return LEVEL_NEVER
        level = int(self.levels.get(normalised, LEVEL_ASK if external else LEVEL_ACT))
        if external:
            level = max(level, LEVEL_ASK)
        return min(level, LEVEL_NEVER)

    def decide(self, action: str, *, external: bool = False) -> AuthorityDecision:
        normalised = self._normalise_action(action)
        level = self.level_for(normalised, external=external)
        if level == LEVEL_NEVER:
            return AuthorityDecision(normalised, level, False, False, "refused",
                                     "human-only action: no executable tool is exposed")
        if level == LEVEL_ASK:
            return AuthorityDecision(normalised, level, False, True, "held",
                                     "approval required for the exact artifact")
        return AuthorityDecision(normalised, level, True, False, "allowed", "internal level 1 action")

    def run(self, action: str, fn: Callable[[], Any], *, external: bool = False,
            artifact: Any = None, approval: Approval | None = None,
            actor: str = "ceo", persona: str = "") -> tuple[AuthorityDecision, Any]:
        """Run ``fn`` only when authority allows it; return ``(decision, result)``."""
        decision = self.decide(action, external=external)
        result = None
        approver = ""
        if decision.requires_approval:
            if approval is not None and approval.valid_for(artifact):
                approver = approval.approver
                decision = AuthorityDecision(decision.action, decision.level, True, True,
                                             "approved", "approved exact artifact", approver)
            elif approval is not None and not approval.approved:
                decision = AuthorityDecision(decision.action, decision.level, False, True,
                                             "declined", "declined by approver", approval.approver)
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
