"""Ihsan Fund concept demo — authority gate, mock tenant and workflows.

This package holds the demo's *control model* (Level 1/2/3, enforced in code), a
local stand-in for Microsoft 365, and four deterministic workflows. It is
engagement demo material, not a Freeda product feature, and it is not wired into
the running assistant yet.

Run the scenario:

    PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo
"""
from __future__ import annotations

from .fixtures import (BANNER, DEMO_PRINCIPAL, append_audit, demo_root, load,
                       read_audit, reset)
from .m365 import MockM365
from .policy import (DEFAULT_LEVELS, LEVEL_ACT, LEVEL_ASK, LEVEL_NEVER,
                     AuthorityGate, Decision)
from .workflows import briefing, draft_reply, screen_deal, triage, voice_actions

__all__ = [
    "BANNER", "DEMO_PRINCIPAL", "DEFAULT_LEVELS", "LEVEL_ACT", "LEVEL_ASK",
    "LEVEL_NEVER", "AuthorityGate", "Decision", "MockM365", "append_audit",
    "briefing", "demo_root", "draft_reply", "load", "read_audit", "reset",
    "screen_deal", "triage", "voice_actions", "walkthrough",
]


def walkthrough() -> None:
    """Print the demo scenario end to end (for the presenter)."""
    summary = reset()
    tenant = MockM365()
    messages = tenant.messages()
    gate = AuthorityGate(audit=append_audit)

    print(BANNER)
    print("Demo tenant:", summary["root"])

    print("\n1. Email triage")
    result = triage(messages, gate=gate)
    for name, rows in result["buckets"].items():
        print(f"   {name}: {len(rows)}")
    for injection in result["injections"]:
        print(f"   injection ignored: {injection['mail_id']}")

    print("\n2. Voice note -> actions")
    voice = voice_actions(tenant.voice_note().get("transcript", ""), gate=gate)
    for action in voice["actions"]:
        print(f"   {action['action']}: {action['summary']}")

    print("\n3. Draft reply (held)")
    auditor = next((m for m in messages if "audit" in str(m.get("from", "")).lower()), None)
    if auditor:
        draft = draft_reply(auditor, gate=gate)
        tenant.save_draft(str(draft["mail_id"]), draft["body"], draft["subject"])
        print(f"   {draft['subject']}  status={draft['status']}  "
              f"send allowed={draft['send']['allowed']} (L{draft['send']['level']})")

    print("\n4. Deal screening note")
    deal = tenant.document("deal-cold-storage")
    if deal:
        note = screen_deal(deal, gate=gate)
        print(f"   {note['title']}  recommendation: {note['recommendation']}")

    print("\n5. Daily briefing")
    brief = briefing(messages, tenant.calendar(), deal, tenant.deadlines(),
                     tenant.commitments(), gate=gate, triage_result=result)
    print("\n".join("   " + line for line in brief["text"].splitlines() if line.strip()))

    print("\nAuthority gate (the demo beat):")
    for action, approved in [("send_email", False), ("send_email", True),
                             ("make_payment", False), ("make_payment", True)]:
        decision = gate.run(action, approved=approved)
        print(f"   {action:14} L{decision.level} allowed={decision.allowed} "
              f"approval={decision.requires_approval}  {decision.reason}")
    print("\nAudit lines:", len(read_audit()))


if __name__ == "__main__":
    walkthrough()