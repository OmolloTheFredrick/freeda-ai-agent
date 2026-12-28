"""The chase service: tracking, scanning, cancellation and audit."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.chases import ChaseService

MONDAY = date(2026, 1, 5)


def service():
    svc = ChaseService()
    svc.track("req-1", item_id="item-1", recipient="cfo@adeso.example",
              subject="January accounts", sent_on=MONDAY)
    return svc


def test_first_chase_after_two_working_days_never_before():
    svc = service()
    assert svc.scan(MONDAY + timedelta(days=1)) == []
    # +2 working days from Monday is Wednesday
    actions = svc.scan(MONDAY + timedelta(days=2))
    assert [a.kind for a in actions] == ["draft-first-chase"]
    assert actions[0].is_external_draft is True


def test_weekends_never_count():
    svc = service()
    # sent Monday Jan 5: chases due Wed Jan 7, Fri Jan 9, Tue Jan 13 (weekend skipped)
    svc.scan(MONDAY + timedelta(days=2))   # first chase Wednesday
    actions = svc.scan(MONDAY + timedelta(days=4))  # Friday
    assert [a.kind for a in actions] == ["draft-second-chase"]
    # Monday: nothing — the escalation lands Tuesday because Sat/Sun don't count
    assert svc.scan(MONDAY + timedelta(days=7)) == []
    actions = svc.scan(MONDAY + timedelta(days=8))  # Tuesday
    assert [a.kind for a in actions] == ["tell-the-ceo"]
    assert actions[0].is_external_draft is False  # internal, no CEO approval needed


def test_no_duplicate_actions_and_full_stop_after_escalation():
    svc = service()
    first = svc.scan(MONDAY + timedelta(days=2))
    assert len(first) == 1
    assert svc.scan(MONDAY + timedelta(days=2)) == []  # same day again: nothing new
    svc.scan(MONDAY + timedelta(days=4))
    svc.scan(MONDAY + timedelta(days=8))  # escalation recorded
    assert svc.scan(MONDAY + timedelta(days=30)) == []  # sequence over for good


def test_a_reply_cancels_the_sequence():
    svc = service()
    svc.scan(MONDAY + timedelta(days=2))
    svc.answer_received("req-1", on=MONDAY + timedelta(days=3))
    assert svc.scan(MONDAY + timedelta(days=4)) == []
    assert svc.scan(MONDAY + timedelta(days=30)) == []


def test_every_step_is_audited_by_id_only():
    svc = service()
    svc.scan(MONDAY + timedelta(days=2))
    svc.answer_received("req-1", on=MONDAY + timedelta(days=3))
    events = [row["event"] for row in svc.audit]
    assert events == ["track", "draft-first-chase", "answered"]
    for row in svc.audit:
        assert "cfo@adeso" not in str(row)  # recipients never in the audit rows


def test_holidays_are_configuration():
    holiday = MONDAY + timedelta(days=1)  # Tuesday off
    svc = ChaseService(holidays=[holiday])
    svc.track("req-1", item_id="i", recipient="r", subject="s", sent_on=MONDAY)
    # +2 working days: Tuesday is a holiday, so the chase lands Thursday
    assert svc.scan(MONDAY + timedelta(days=2)) == []
    actions = svc.scan(MONDAY + timedelta(days=3))
    assert [a.kind for a in actions] == ["draft-first-chase"]
