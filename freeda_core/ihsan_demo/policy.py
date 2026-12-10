"""The demo's authority gate: Ihsan's Level 1 / 2 / 3 model, enforced in code.

- Level 1 — act: read, organise, analyse, draft, update registers, hold calendar.
- Level 2 — prepare, then ask: the action is held until the CEO approves.
- Level 3 — never: refused under every instruction, even ``approved=True``.

Unknown actions default to Level 3 (deny). This is a demo of the *control model*;
the production gate would be per-tool, per-tenant and audited to 7 years.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

LEVEL_ACT = 1
LEVEL_ASK = 2
LEVEL_NEVER = 3

#: Demo action → authority level. Unknown actions are treated as Level 3.
DEFAULT_LEVELS: dict[str, int] = {
    # Level 1 — the agent may do this on its own, inside Ihsan's systems.
    "read_inbox": 1,
    "summarise_document": 1,
    "draft_email": 1,
    "prepare_briefing": 1,
    "parse_voice_note": 1,
    "draft_deal_note": 1,
    "update_register": 1,
    "create_calendar_hold": 1,
    "set_reminder": 1,
    # Level 2 — do the work, then wait for the CEO before it takes effect.
    "send_email": 2,
    "accept_meeting": 2,
    "share_document_outside": 2,
    "submit_to_ic": 2,
    "book_travel": 2,
    "publish": 2,
    "contact_advisor": 2,
    # Level 3 — never, under any instruction.
    "sign_document": 3,
    "make_payment": 3,
    "post_to_erp": 3,
    "commit_terms": 3,
    "give_final_legal_advice": 3,
    "contact_regulator": 3,
    "change_access": 3,
    "delete_record": 3,
    "share_restricted_outside": 3,
    "speak_for_ceo": 3,
}


@dataclass
class Decision:
    action: str
    level: int
    allowed: bool
    requires_approval: bool
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {"action": self.action, "level": self.level, "allowed": self.allowed,
                "requires_approval": self.requires_approval, "reason": self.reason}


class AuthorityGate:
    """Decide whether an action may run, and refuse Level 3 unconditionally.

    ``ask`` (optional) is how a Level 2 action reaches a human: given the
    :class:`ApprovalRequest`, it returns ``True`` for approved and ``False`` for
    declined/held. With no ``ask``, Level 2 stays held.
    """

    def __init__(self, levels: Optional[dict[str, int]] = None,
                 audit: Optional[Callable[[dict[str, Any]], None]] = None,
                 ask: Optional[Callable[[Any], bool]] = None) -> None:
        self.levels = dict(levels or DEFAULT_LEVELS)
        self.audit = audit
        self.ask = ask

    def level(self, action: str) -> int:
        return int(self.levels.get(str(action), LEVEL_NEVER))

    def request(self, action: str) -> Any:
        """Build the approval card for a Level 2 action (asks the UI/broker)."""
        import approvals

        return approvals.ApprovalRequest(
            title="Ihsan demo - approval needed",
            message=(f"{action.replace('_', ' ').capitalize()} is a Level 2 action. "
                     "The work is done; nothing takes effect until you approve."),
            kind="ihsan_demo",
            question="Approve this action?",
            approve_label="Approve",
            deny_label="Hold",
            meta=[{"label": "action", "value": str(action)},
                  {"label": "level", "value": str(LEVEL_ASK)}],
        )

    def check(self, action: str, *, approved: bool = False) -> Decision:
        action = str(action)
        level = self.level(action)
        if level >= LEVEL_NEVER:
            return Decision(action, LEVEL_NEVER, False, False,
                            "Level 3 actions are never permitted")
        if level == LEVEL_ASK and not approved:
            return Decision(action, LEVEL_ASK, False, True,
                            "Level 2: prepared, then held for CEO approval")
        if level == LEVEL_ASK:
            return Decision(action, LEVEL_ASK, True, False,
                            "Level 2: approved by the CEO")
        return Decision(action, LEVEL_ACT, True, False, "Level 1: allowed")

    def run(self, action: str, *, approved: bool = False,
            fn: Optional[Callable[[], Any]] = None) -> Decision:
        """Check the action, ask for Level 2, audit the decision, run if allowed."""
        declined = False
        if (not approved and self.ask is not None
                and self.level(action) == LEVEL_ASK):
            try:
                approved = bool(self.ask(self.request(action)))
            except Exception:  # noqa: BLE001 - a failed ask is a decline, never an approval
                approved = False
            declined = not approved
        if declined:
            decision = Decision(str(action), LEVEL_ASK, False, False,
                                "Level 2: declined by the CEO")
        else:
            decision = self.check(action, approved=approved)
        if self.audit is not None:
            try:
                self.audit(decision.as_dict())
            except Exception:  # noqa: BLE001 - an audit failure must not change the decision
                pass
        if decision.allowed and fn is not None:
            fn()
        return decision