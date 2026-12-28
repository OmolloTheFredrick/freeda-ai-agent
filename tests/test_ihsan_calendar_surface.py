"""The calendar: 7-day week, Busy for others, private automatically, other-side time."""
from datetime import date

from freeda_core.ihsan_personas.ui.surfaces.calendar import (
    Meeting, MeetingTimeRequest, render_calendar, validate_calendar_html, visible_title,
)

TODAY = date(2026, 1, 5)  # a Monday


def meeting(title, **kw):
    kw.setdefault("day", TODAY)
    kw.setdefault("time", "10:00")
    kw.setdefault("function", "my-office")
    return Meeting(title, **kw)


def test_week_is_seven_days_from_today():
    html = render_calendar([], TODAY, [])
    assert validate_calendar_html(html) == []
    assert html.count('class="day"') == 7
    assert TODAY.isoformat() in html


def test_others_see_only_busy():
    m = meeting("budget review with the auditor")
    html = render_calendar([m], TODAY, [], viewer_is_ceo=False)
    assert "Busy" in html
    assert "budget review" not in html
    assert validate_calendar_html(html, viewer_is_ceo=False) == []


def test_sensitive_meetings_are_private_automatically():
    board = meeting("board call", kind="board")
    hr = meeting("probation review", kind="hr")
    normal = meeting("supplier intro")
    assert board.is_private() and hr.is_private() and not normal.is_private()
    html = render_calendar([board, normal], TODAY, [])
    assert visible_title(board, True) == "Private"
    assert visible_title(normal, True) == "supplier intro"


def test_meetings_coloured_by_function():
    m = meeting("deal screening", function="investments")
    html = render_calendar([m], TODAY, [])
    assert "#0F6E56" in html


def test_other_side_local_time_shows():
    m = meeting("Dubai funder call", other_side_time="11:00 Dubai")
    html = render_calendar([m], TODAY, [])
    assert "11:00 Dubai" in html
    # but never for other viewers
    others = render_calendar([m], TODAY, [], viewer_is_ceo=False)
    assert "11:00 Dubai" not in others


def test_meeting_times_split_waiting_from_handled():
    requests = [
        MeetingTimeRequest("clash: board call vs funder", needs_ceo=True),
        MeetingTimeRequest("unknown sender asked for time", needs_ceo=False, how_handled="holding reply"),
    ]
    html = render_calendar([], TODAY, requests)
    assert 'data-action="open-review-panel"' in html   # approve all opens the panel
    assert "clash: board call vs funder" in html
    assert "holding reply" in html


def test_approve_all_never_means_blind_send():
    requests = [MeetingTimeRequest("external request", needs_ceo=True)]
    html = render_calendar([], TODAY, requests)
    # the button opens the review panel — there is no approve-and-send-all
    assert 'data-action="approve-all"' not in html


def test_next_week_at_a_glance():
    glance = {"busiest-day": "Wednesday", "note": "travel to Nairobi Thursday"}
    html = render_calendar([], TODAY, [], next_week_glance=glance)
    assert "Next week at a glance" in html and "Wednesday" in html
