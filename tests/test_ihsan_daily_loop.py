"""The daily loop: persistence, item lifecycle and the wired heartbeat."""
from datetime import date, timedelta

import pytest

from freeda_core.ihsan_personas.daily_loop import DailyLoop
from freeda_core.ihsan_personas.escalation import CRITICAL, IMPORTANT, ROUTINE
from freeda_core.ihsan_personas.items import Item

TODAY = date(2026, 1, 5)


def item(iid, **kw):
    kw.setdefault("function", "governance")
    kw.setdefault("type_label", "approval")
    kw.setdefault("title", iid)
    return Item(item_id=iid, **kw)


def loop(tmp_path):
    return DailyLoop(tmp_path / "state")


def test_items_persist_across_instances(tmp_path):
    first = loop(tmp_path)
    first.add_item(item("a1", urgency=IMPORTANT, needs_ceo=True,
                        due=TODAY + timedelta(days=1)))
    second = loop(tmp_path)
    assert [i.item_id for i in second.items()] == ["a1"]


def test_complete_disappears_everywhere_but_stays_on_record(tmp_path):
    lp = loop(tmp_path)
    lp.add_item(item("a1"))
    lp.complete_item("a1")
    assert lp.items() == []
    assert [i.item_id for i in lp.items(include_done=True)] == ["a1"]


def test_snooze_survives_restart(tmp_path):
    lp = loop(tmp_path)
    lp.add_item(item("a1", urgency=CRITICAL, needs_ceo=True))
    lp.snooze_item("a1", TODAY + timedelta(days=4))
    fresh = loop(tmp_path)
    result = fresh.tick(TODAY)
    assert result.ceo_badge_count == 0
    assert len(result.needs_you.remind_me_later) == 1
    # and it returns on its own after the snooze expires
    assert fresh.tick(TODAY + timedelta(days=5)).ceo_badge_count == 1


def test_tick_integrates_items_and_chases(tmp_path):
    lp = loop(tmp_path)
    lp.add_item(item("waiting", urgency=IMPORTANT, needs_ceo=True))
    lp.chases.track("req-1", item_id="waiting", recipient="lawyer@example.com",
                    subject="contract draft", sent_on=TODAY)
    day2 = lp.tick(TODAY + timedelta(days=2))
    assert [a.kind for a in day2.chase_actions] == ["draft-first-chase"]
    assert day2.counts["governance"]["needs-ceo"] == 1
    # answering the request doesn't complete the item — that's separate work —
    # but it stops the chases
    lp.chases.answer_received("req-1", on=TODAY + timedelta(days=3))
    assert lp.tick(TODAY + timedelta(days=4)).chase_actions == []


def test_late_items_escalate_inside_the_loop(tmp_path):
    lp = loop(tmp_path)
    lp.add_item(item("late-one", urgency=IMPORTANT, needs_ceo=True,
                     due=TODAY))
    result = lp.tick(TODAY + timedelta(days=1))
    # Important past due shows as Critical in the badge maths
    assert result.counts["governance"]["critical"] == 1


def test_corrupt_store_fails_loudly(tmp_path):
    lp = loop(tmp_path)
    lp.add_item(item("a1"))
    (tmp_path / "state" / "daily-loop-items.json").write_text("not json")
    with pytest.raises(Exception):
        loop(tmp_path)
