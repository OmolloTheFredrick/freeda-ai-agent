"""The persona scan cycle: one heartbeat over items, chases and triggers."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.escalation import CRITICAL, IMPORTANT, ROUTINE
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import critical_first_summary, run_scan

TODAY = date(2026, 1, 5)  # Monday


def item(iid, **kw):
    kw.setdefault("function", "investments")
    kw.setdefault("type_label", "decision")
    kw.setdefault("title", iid)
    return Item(item_id=iid, **kw)


def test_empty_scan_is_quiet():
    result = run_scan([], ChaseService(), TODAY)
    assert result.ceo_badge_count == 0
    assert result.chase_actions == []
    assert critical_first_summary(result) == "nothing needs the CEO"
    assert result.counts_nest is True


def test_scan_groups_counts_and_badges():
    items = [
        item("c1", urgency=CRITICAL, needs_ceo=True),
        item("i1", urgency=IMPORTANT, needs_ceo=True, due=TODAY + timedelta(days=3)),
        item("r1", urgency=ROUTINE, needs_ceo=False),
    ]
    result = run_scan(items, ChaseService(), TODAY)
    assert result.ceo_badge_count == 2  # r1 doesn't need the CEO
    assert result.counts["investments"]["critical"] == 1
    assert result.counts_nest is True
    summary = critical_first_summary(result)
    assert summary.startswith("1 critical")


def test_scan_produces_due_chases_as_gated_drafts():
    svc = ChaseService()
    svc.track("req-1", item_id="i1", recipient="partner@example.com",
              subject="data request", sent_on=TODAY)
    # nothing on the day itself
    assert run_scan([], svc, TODAY).chase_actions == []
    # the first chase lands +2 working days, as an external draft needing approval
    result = run_scan([], svc, TODAY + timedelta(days=2))
    assert len(result.chase_actions) == 1
    assert result.chase_actions[0].is_external_draft is True
    assert "1 chases due" in critical_first_summary(result)


def test_trigger_events_become_immediate_notifications():
    events = [{"trigger": "payment-or-bank-change-request",
               "detail": "vendor asked to change bank details"}]
    result = run_scan([], ChaseService(), TODAY, trigger_events=events)
    assert len(result.priority_notifications) == 1
    note = result.priority_notifications[0]
    assert note["priority"] == "immediate"
    assert note["trigger"] == "payment-or-bank-change-request"


def test_the_cycle_is_deterministic_and_pure():
    items = [item("x", urgency=IMPORTANT, needs_ceo=True, due=TODAY + timedelta(days=1))]
    svc1, svc2 = ChaseService(), ChaseService()
    for svc in (svc1, svc2):
        svc.track("r", item_id="x", recipient="a@b.c", subject="s", sent_on=TODAY)
    first = run_scan(items, svc1, TODAY + timedelta(days=2))
    second = run_scan(items, svc2, TODAY + timedelta(days=2))
    assert [a.kind for a in first.chase_actions] == [a.kind for a in second.chase_actions]
    assert first.ceo_badge_count == second.ceo_badge_count


def test_snoozed_items_stay_out_of_the_badge():
    snoozed = item("s", urgency=CRITICAL, needs_ceo=True,
                   snoozed_until=TODAY + timedelta(days=5))
    result = run_scan([snoozed], ChaseService(), TODAY)
    assert result.ceo_badge_count == 0
    assert len(result.needs_you.remind_me_later) == 1
