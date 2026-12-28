"""The unified item model: five status words, Needs-you grouping and folding,
Remind-me-later semantics, nested counting (Build List §4/§5)."""
from datetime import date, timedelta

import pytest

from freeda_core.ihsan_personas.escalation import CRITICAL, IMPORTANT, ROUTINE
from freeda_core.ihsan_personas.items import Item, counts_nest, function_counts, group_needs_you

TODAY = date(2026, 1, 5)  # a Monday


def item(iid, **kw):
    kw.setdefault("function", "investments")
    kw.setdefault("type_label", "decision")
    kw.setdefault("title", iid)
    return Item(item_id=iid, **kw)


def test_only_five_status_words_survive():
    for word in ("not-started", "in-progress", "waiting-on", "done", "late"):
        assert item("x", status=word).status == word
    for banned in ("pending", "in-review", "drafting", "to-do"):
        with pytest.raises(ValueError):
            item("x", status=banned)


def test_waiting_on_normalised_with_whom():
    assert item("x", status="waiting-on-adeso").status == "waiting-on"


def test_red_alerts_and_type_labels_validated():
    for label in ("alert", "decision", "approval", "deadline", "message"):
        assert item("x", type_label=label).type_label == label
    with pytest.raises(ValueError):
        item("x", type_label="notification")


def test_grouping_bands_and_order():
    items = [
        item("overdue-routine", urgency=ROUTINE, due=TODAY - timedelta(days=2)),
        item("overdue-important", urgency=IMPORTANT, due=TODAY - timedelta(days=1)),
        item("critical-undated", urgency=CRITICAL),
        item("due-today", urgency=ROUTINE, due=TODAY),
        item("due-in-3", urgency=ROUTINE, due=TODAY + timedelta(days=3)),
        item("due-in-30", urgency=ROUTINE, due=TODAY + timedelta(days=30)),
        item("undated-routine", urgency=ROUTINE),
    ]
    g = group_needs_you(items, TODAY)
    assert [i.item_id for i in g.overdue] == ["overdue-important", "overdue-routine"]
    # late escalation: important-overdue shows critical and sorts first; critical undated is today
    assert g.today[0].item_id in ("critical-undated",)
    assert "due-today" in [i.item_id for i in g.today]
    assert [i.item_id for i in g.this_week] == ["due-in-3"]
    assert "due-in-30" in [i.item_id for i in g.later]
    assert "undated-routine" in [i.item_id for i in g.later]


def test_undated_important_surfaces_today():
    g = group_needs_you([item("imp", urgency=IMPORTANT)], TODAY)
    assert [i.item_id for i in g.today] == ["imp"]


def test_this_week_folds_when_long():
    items = [item(f"w{n}", urgency=ROUTINE, due=TODAY + timedelta(days=2)) for n in range(11)]
    g = group_needs_you(items, TODAY)
    assert g.this_week_folded is True
    g2 = group_needs_you(items[:10], TODAY)
    assert g2.this_week_folded is False


def test_remind_me_later_uncounted_but_due_date_wins():
    snoozed = item("snoozed", urgency=IMPORTANT, needs_ceo=True,
                   snoozed_until=TODAY + timedelta(days=3))
    g = group_needs_you([snoozed], TODAY)
    assert [i.item_id for i in g.remind_me_later] == ["snoozed"]
    assert g.counts()["total-needing-ceo"] == 0
    # an item whose due date falls before its snooze expiry comes back at the
    # due date, not the snooze expiry: the due date always brings it back first
    due_soon = item("due", urgency=IMPORTANT, needs_ceo=True, due=TODAY + timedelta(days=1),
                    snoozed_until=TODAY + timedelta(days=3))
    g2 = group_needs_you([due_soon], TODAY + timedelta(days=1))
    assert [i.item_id for i in g2.remind_me_later] == []
    assert "due" in [i.item_id for i in g2.today]
    assert g2.counts()["total-needing-ceo"] == 1
    # and once the snooze expires it comes back on its own
    g3 = group_needs_you([snoozed], TODAY + timedelta(days=4))
    assert [i.item_id for i in g3.remind_me_later] == []
    assert g3.counts()["total-needing-ceo"] == 1


def test_done_items_disappear_everywhere():
    g = group_needs_you([item("done1", done=True)], TODAY)
    assert g.all_active() == [] and g.remind_me_later == []


def test_counts_nest_across_functions():
    items = [
        item("i1", function="investments", needs_ceo=True, urgency=IMPORTANT),
        item("i2", function="investments", needs_ceo=True, urgency=ROUTINE),
        item("g1", function="governance", needs_ceo=True, urgency=CRITICAL),
        item("o1", function="my-office", needs_ceo=True, urgency=ROUTINE),
        item("not-ceo", function="governance", needs_ceo=False, urgency=CRITICAL),
    ]
    fc = function_counts(items, TODAY)
    assert fc["investments"]["needs-ceo"] == 2
    assert fc["governance"]["critical"] == 1
    assert sum(c["needs-ceo"] for c in fc.values()) == 4  # not-ceo excluded
    assert counts_nest(items, TODAY) is True
