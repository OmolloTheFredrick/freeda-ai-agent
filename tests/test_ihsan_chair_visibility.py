"""The chair's power over the CEO's requests is never invisible to her.

The kernel was complete but the wires were missing: undo was a claim on a
card with no control behind it, and the same-day report to the CEO had no
consumer. These tests pin the wiring, not just the mechanism.
"""
from datetime import date, datetime, timedelta

import pytest

from freeda_core.ihsan_personas.chair_queue import ChairQueueError, demo_queue
from freeda_core.ihsan_personas.ui.subpage_content import trip_requests_content

TODAY = date(2026, 12, 28)


def test_the_ceo_sees_her_request_checked_and_waiting():
    html = trip_requests_content(demo_queue(), TODAY)
    assert "in the chair's queue, checked, waiting" in html
    assert "Within the travel and expense policy" in html
    assert "never approves her own" in html


def test_the_chairs_action_is_reported_to_the_ceo_the_same_day():
    queue = demo_queue()
    queue.act("trip-city2-feb", "reject", datetime(2026, 12, 28, 16, 30), "card")
    html = trip_requests_content(queue, TODAY)
    assert "rejected by the board chair" in html
    assert "From the chair, today" in html
    assert "16:30" in html


def test_the_undo_is_visible_to_the_ceo_too():
    queue = demo_queue()
    rec = queue.act("trip-city2-feb", "approve", datetime(2026, 12, 28, 14, 0), "card")
    queue.undo(rec, datetime(2026, 12, 28, 14, 0, 10))
    html = trip_requests_content(queue, TODAY)
    assert "an action was undone inside the 15 seconds" in html


def test_the_undo_control_exists_where_the_action_is_confirmed():
    # the card claims 15 seconds to undo — a control must exist or the claim is theatre
    js = open("core/freeda_core/ihsan_personas/ui/static/portal.js").read()
    assert "data-chair-undo" in js and "/portal/api/chair-undo" in js


def test_the_undo_api_is_served():
    src = open("core/freeda_core/ihsan_personas/ui/server.py").read()
    assert '"/portal/api/chair-undo"' in src
    assert "queue.undo(" in src


def test_the_kernel_refuses_after_15_seconds_and_the_refusal_is_the_honest_answer():
    queue = demo_queue()
    rec = queue.act("trip-city2-feb", "approve", datetime(2026, 12, 28, 14, 0), "card")
    with pytest.raises(ChairQueueError, match="15 seconds"):
        queue.undo(rec, datetime(2026, 12, 28, 14, 0, 16))


def test_the_trip_requests_page_is_wired_into_the_server():
    src = open("core/freeda_core/ihsan_personas/ui/server.py").read()
    assert "trip_requests_content" in src
    assert "/p/my-office/travel-expenses/trip-requests" in src


def test_correct_english_for_every_chair_action():
    for action, past in (("approve", "approved"), ("reject", "rejected"), ("edit", "edited")):
        queue = demo_queue()
        queue.act("trip-city2-feb", action, datetime(2026, 12, 28, 10, 0), "card")
        html = trip_requests_content(queue, TODAY)
        assert f"{past} by the board chair" in html
