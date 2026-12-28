"""The chair queue: trips land checked, undo is 15 seconds, the CEO knows same-day."""
from datetime import date, datetime, timedelta

import pytest

from freeda_core.ihsan_personas.chair_queue import (
    UNDO_SECONDS, ChairQueue, ChairQueueError, TripRequest, demo_queue,
)


def test_trip_lands_in_the_chairs_for_you_checked():
    queue = demo_queue()
    item = queue.items[0]
    line = item.for_you_line()
    assert "CEO trip request" in line["title"] and line["action"] == "approve"
    # the verification ticks are the mockup's four, verbatim
    assert "Within the travel and expense policy" in item.checks
    assert "Within the budget line" in item.checks
    assert "No clash with board or committee meetings" in item.checks
    assert any(c.startswith("Security check") for c in item.checks)


def test_the_chair_sees_only_the_attached_documents():
    queue = demo_queue()
    assert queue.items[0].request.attachments == ["The invitation", "Draft itinerary"]


def test_undo_window_is_fifteen_seconds_not_more():
    assert UNDO_SECONDS == 15
    queue = demo_queue()
    rec = queue.act("trip-city2-feb", "approve", datetime(2026, 12, 28, 14, 0), "card")
    queue.undo(rec, datetime(2026, 12, 28, 14, 0, 14))
    assert rec.undone


def test_after_fifteen_seconds_the_action_stands():
    queue = demo_queue()
    rec = queue.act("trip-city2-feb", "approve", datetime(2026, 12, 28, 14, 0), "card")
    with pytest.raises(ChairQueueError, match="15 seconds"):
        queue.undo(rec, datetime(2026, 12, 28, 14, 0, 16))


def test_every_action_is_logged_back_to_the_ceo_the_same_day():
    queue = demo_queue()
    queue.act("trip-city2-feb", "reject", datetime(2026, 12, 28, 16, 30), "card")
    report = queue.ceo_report(date(2026, 12, 28))
    assert len(report) == 1 and report[0]["action"] == "reject"
    # and nothing leaks into other days
    assert queue.ceo_report(date(2026, 12, 29)) == []


def test_undo_itself_is_reported():
    queue = demo_queue()
    rec = queue.act("trip-city2-feb", "approve", datetime(2026, 12, 28, 14, 0), "card")
    queue.undo(rec, datetime(2026, 12, 28, 14, 0, 5))
    report = queue.ceo_report(date(2026, 12, 28))
    assert any("undone" in line["action"] for line in report)


def test_the_only_actions_are_approve_edit_reject():
    queue = demo_queue()
    with pytest.raises(ChairQueueError, match="not a chair action"):
        queue.act("trip-city2-feb", "sign", datetime(2026, 12, 28), "card")


def test_unknown_requests_are_errors():
    queue = demo_queue()
    with pytest.raises(ChairQueueError, match="no request"):
        queue.act("invented", "approve", datetime(2026, 12, 28), "card")
