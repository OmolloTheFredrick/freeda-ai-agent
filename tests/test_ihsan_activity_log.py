"""W14: the activity log — kinds fixed, newest first, corrections as entries."""
import pytest
from freeda_core.ihsan_personas.ui.surfaces.activity_log import (
    ENTRY_KINDS, render_activity_log, render_entry, validate_activity_html,
)


def entry(kind, day_not_needed=True, **kw):
    kw.setdefault("what", "chase to the ministry")
    kw.setdefault("time", "09:14")
    return {"kind": kind, **kw}


def test_page_holds_the_contract():
    html = render_activity_log({"2026-01-19": [entry("Sent")]})
    assert validate_activity_html(html) == []


def test_the_seven_kinds_are_fixed():
    assert ENTRY_KINDS == ("Sent", "Filed", "Approved", "Drafted", "Chased", "Changed", "Not done")
    with pytest.raises(ValueError, match="not an activity-log kind"):
        render_entry(entry("Deleted"))   # deletion is not a thing that exists


def test_newest_day_first():
    html = render_activity_log({
        "2026-01-17": [entry("Filed")],
        "2026-01-19": [entry("Sent")],
        "2026-01-18": [entry("Drafted")],
    })
    positions = [html.index('data-day="2026-01-19"'), html.index('data-day="2026-01-18"'),
                 html.index('data-day="2026-01-17"')]
    assert positions == sorted(positions)


def test_entries_carry_time_kind_what_and_who():
    html = render_activity_log({"2026-01-19": [entry("Approved", who="the CEO")]})
    assert "09:14" in html and "Approved" in html and "the CEO" in html


def test_corrections_propose_style_rules_with_approve():
    summary = {"done": 12, "sent": 5, "unfinished": 1,
               "corrections": [{"what": "shortened the greeting"}]}
    html = render_activity_log({}, summary)
    assert "shortened the greeting" in html
    assert 'data-action="approve-rule"' in html
    assert "12 done · 5 sent after approval · 1 could not finish" in html


def test_no_filters_only_search():
    html = render_activity_log({"2026-01-19": [entry("Sent")]})
    assert 'data-role="search-only"' in html
    assert validate_activity_html(html + 'data-role="filter"') != []
