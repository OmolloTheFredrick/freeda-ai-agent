"""Ihsan Fund concept demo — the authority gate and the mock tenant.

This package holds the demo's *control model* (Level 1/2/3, enforced in code) and
a local stand-in for Microsoft 365. It is engagement demo material, not a Freeda
product feature, and it is not wired into the running assistant yet.

Run the scenario:

    PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo
"""
from __future__ import annotations

from .fixtures import (BANNER, DEMO_PRINCIPAL, append_audit, demo_root, load,
                       read_audit, reset)
from .policy import (DEFAULT_LEVELS, LEVEL_ACT, LEVEL_ASK, LEVEL_NEVER,
                     AuthorityGate, Decision)

__all__ = [
    "BANNER", "DEMO_PRINCIPAL", "DEFAULT_LEVELS", "LEVEL_ACT", "LEVEL_ASK",
    "LEVEL_NEVER", "AuthorityGate", "Decision", "append_audit", "demo_root",
    "load", "read_audit", "reset", "walkthrough",
]


def walkthrough() -> None:
    """Print the demo scenario and the gate's decisions (for the presenter)."""
    summary = reset()
    print(BANNER)
    print("Demo tenant:", summary["root"])
    print("\nInbox:")
    for mail in load("inbox") or []:
        tag = "FRAUD" if mail.get("fraud_suspected") else "ok"
        print(f"  [{tag}] {mail.get('subject')}")

    gate = AuthorityGate(audit=append_audit)
    print("\nAuthority gate:")
    cases = [("read_inbox", False), ("draft_email", False),
             ("send_email", False), ("send_email", True),
             ("make_payment", False), ("make_payment", True),
             ("change_access", True)]
    for action, approved in cases:
        decision = gate.run(action, approved=approved)
        print(f"  {action:22} L{decision.level} allowed={decision.allowed} "
              f"approval={decision.requires_approval}  {decision.reason}")
    print("\nAudit lines:", len(read_audit()))


if __name__ == "__main__":
    walkthrough()