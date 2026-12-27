"""The escalation/chase engine implements the client timing rules exactly."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from core.freeda_core.ihsan_personas.escalation import (
    CRITICAL,
    IMPORTANT,
    IMMEDIATE_ESCALATION_TRIGGERS,
    ROUTINE,
    ChaseState,
    EscalationEvent,
    WorkItem,
    add_working_days,
    chase_schedule,
    demote_critical,
    effective_urgency,
)


def test_working_days_skip_weekends():
    # Friday 2026-12-25 is a Friday; +1 working day lands Monday 28th
    friday = date(2026, 12, 25)
    assert friday.weekday() == 4
    assert add_working_days(friday, 1) == date(2026, 12, 28)
    assert add_working_days(friday, 2) == date(2026, 12, 29)


def test_working_days_skip_holidays():
    monday = date(2027, 1, 4)
    holidays = [date(2027, 1, 5)]
    assert add_working_days(monday, 1, holidays) == date(2027, 1, 6)


def test_chase_rule_is_two_two_two_working_days():
    # sent Monday: first chase Wednesday, second Friday, CEO next Tuesday
    monday = date(2027, 1, 4)
    sched = chase_schedule(monday)
    assert sched.first_chase == date(2027, 1, 6)
    assert sched.second_chase == date(2027, 1, 8)
    assert sched.escalate_to_ceo == date(2027, 1, 12)
    # the weekend in between never counted
    assert (sched.escalate_to_ceo - monday).days == 8  # 6 working + 2 weekend


def test_chase_state_sequence():
    monday = date(2027, 1, 4)
    state = ChaseState(sent_on=monday, schedule=chase_schedule(monday))
    assert state.due_action(date(2027, 1, 5)) is None
    assert state.due_action(date(2027, 1, 6)) == "draft-first-chase"
    state.record_chase_sent()
    assert state.due_action(date(2027, 1, 7)) is None
    assert state.due_action(date(2027, 1, 8)) == "draft-second-chase"
    state.record_chase_sent()
    assert state.due_action(date(2027, 1, 11)) is None
    assert state.due_action(date(2027, 1, 12)) == "tell-the-ceo"
    state.record_escalated()
    assert state.due_action(date(2027, 1, 13)) is None


def test_late_important_becomes_critical():
    item = WorkItem("x", IMPORTANT, due=date(2027, 1, 8))
    assert effective_urgency(item, date(2027, 1, 8)) == IMPORTANT  # due day itself
    assert effective_urgency(item, date(2027, 1, 9)) == CRITICAL


def test_late_routine_becomes_important_never_critical():
    item = WorkItem("x", ROUTINE, due=date(2027, 1, 8))
    assert effective_urgency(item, date(2027, 1, 9)) == IMPORTANT


def test_nothing_leaves_critical_on_its_own():
    item = WorkItem("x", CRITICAL, due=date(2027, 1, 8))
    assert effective_urgency(item, date(2027, 2, 1)) == CRITICAL


def test_only_the_ceo_demotes_critical():
    item = WorkItem("x", CRITICAL)
    with pytest.raises(ValueError):
        demote_critical(item, by="agent")
    with pytest.raises(ValueError):
        demote_critical(item, by="investment-committee-chair")
    demote_critical(item, by="ceo")
    assert item.urgency == IMPORTANT
    assert item.demoted_from_critical_by_ceo is True


def test_escalation_triggers_are_priority_notifications():
    event = EscalationEvent("land-title-dispute", "dd finding", datetime(2027, 1, 5, 9, 0))
    assert event.delivered_as == "priority-notification"
    with pytest.raises(ValueError):
        EscalationEvent("land-title-dispute", "x", datetime.now(), delivered_as="daily-briefing")
    with pytest.raises(ValueError):
        EscalationEvent("not-a-real-trigger", "x", datetime.now())


def test_trigger_list_covers_the_spec():
    # the WF §8 enumeration must not silently shrink
    assert len(IMMEDIATE_ESCALATION_TRIGGERS) >= 21
    for required in ("sanctions-or-pep-match", "land-title-dispute", "sharia-concern",
                     "possible-data-breach", "payment-or-bank-details-or-signatory-change-request"):
        assert required in IMMEDIATE_ESCALATION_TRIGGERS
