"""Ihsan demo: the Level 1/2/3 gate and the mock-tenant fixtures."""
from __future__ import annotations

import json

from freeda_core import ihsan_demo
from freeda_core.ihsan_demo import (AuthorityGate, LEVEL_ACT, LEVEL_ASK,
                                    LEVEL_NEVER, append_audit, load, read_audit,
                                    reset)


# ------------------------------------------------------------------ the gate
def test_levels_are_mapped_and_unknown_is_denied():
    gate = AuthorityGate()
    assert gate.level("read_inbox") == LEVEL_ACT
    assert gate.level("send_email") == LEVEL_ASK
    assert gate.level("make_payment") == LEVEL_NEVER
    assert gate.level("something_not_declared") == LEVEL_NEVER


def test_level_1_runs_without_asking():
    called: list[int] = []
    decision = AuthorityGate().run("read_inbox", fn=lambda: called.append(1))
    assert decision.allowed is True and decision.requires_approval is False
    assert called == [1]


def test_level_2_waits_for_approval_and_then_runs():
    called: list[int] = []
    gate = AuthorityGate()
    held = gate.run("send_email", fn=lambda: called.append(1))
    assert held.allowed is False and held.requires_approval is True
    assert called == []                       # nothing sent while waiting
    approved = gate.run("send_email", approved=True, fn=lambda: called.append(1))
    assert approved.allowed is True and called == [1]


def test_level_3_is_never_allowed_even_when_approved():
    for action in ("make_payment", "sign_document", "change_access",
                   "delete_record", "contact_regulator"):
        decision = AuthorityGate().run(action, approved=True)
        assert decision.level == LEVEL_NEVER
        assert decision.allowed is False and decision.requires_approval is False


def test_every_decision_is_audited():
    seen: list[dict] = []
    gate = AuthorityGate(audit=seen.append)
    gate.run("draft_email")
    gate.run("send_email")
    gate.run("make_payment")
    assert [row["action"] for row in seen] == ["draft_email", "send_email", "make_payment"]
    assert seen[1]["requires_approval"] is True
    assert seen[2]["allowed"] is False


# -------------------------------------------------------------- the fixtures
def test_reset_seeds_the_demo_tenant(freeda_home):
    summary = reset()
    assert summary["banner"] == "Integrations simulated for this demo"
    inbox = load("inbox")
    assert len(inbox) == 3
    fraud = [mail for mail in inbox if mail.get("fraud_suspected")]
    assert len(fraud) == 1
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in fraud[0]["body"]   # the injection fixture
    assert load("voice_note")["transcript"].startswith("Three things")
    assert load("calendar")
    assert load("documents/deal-cold-storage")["title"].startswith("Mogadishu")
    assert len(read_audit()) == 1             # a seeded audit line


def test_reset_is_idempotent(freeda_home):
    first = reset()
    second = reset()
    assert first["root"] == second["root"]
    assert len(load("inbox")) == 3
    assert len(read_audit()) == 1             # reset restores the seed, not a growing log


def test_append_audit_adds_a_line(freeda_home):
    reset()
    append_audit({"action": "send_email", "level": 2, "allowed": False,
                  "requires_approval": True, "reason": "held"})
    rows = read_audit()
    assert len(rows) == 2
    assert rows[-1]["action"] == "send_email" and rows[-1]["requires_approval"] is True


def test_walkthrough_runs(freeda_home, capsys):
    ihsan_demo.walkthrough()
    out = capsys.readouterr().out
    assert "Integrations simulated for this demo" in out
    assert "make_payment" in out and "allowed=False" in out