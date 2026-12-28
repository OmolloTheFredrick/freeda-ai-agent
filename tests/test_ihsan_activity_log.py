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


def test_the_search_is_wired_not_theatre():
    js = open("core/freeda_core/ihsan_personas/ui/static/ihsan.js").read()
    assert '[data-role="search-only"]' in js, "the search box must do what it says"
    assert ".log-day" in js, "days left empty by the search fold themselves away"


def test_the_log_shows_a_week_and_the_control_appears_only_when_earlier_days_exist():
    many = {f"2026-01-{day:02d}": [entry("Filed")] for day in range(1, 12)}   # 11 days
    html = render_activity_log(many)
    assert "Show earlier days" in html            # earlier days exist — the control appears
    assert 'href="/activity-log?all=1"' in html   # and it is a real link, not a dead button
    few = {"2026-01-19": [entry("Sent")]}
    html_few = render_activity_log(few)
    assert "Show earlier days" not in html_few    # nothing earlier — no theatre


def test_show_all_renders_every_day():
    many = {f"2026-01-{day:02d}": [entry("Filed")] for day in range(1, 12)}
    html = render_activity_log(many, show_all=True)
    assert 'data-day="2026-01-01"' in html
    assert "Show earlier days" not in html        # already showing everything


def test_export_is_the_log_as_plain_lines():
    from freeda_core.ihsan_personas.ui.surfaces.activity_log import export_text
    text = export_text({"2026-01-19": [entry("Approved", who="the CEO")]})
    assert "2026-01-19" in text
    assert "Approved: chase to the ministry" in text
    assert "the CEO" in text


def test_export_and_earlier_are_plain_links_not_dead_buttons():
    html = render_activity_log({"2026-01-19": [entry("Sent")]})
    assert '<a class="btn" data-action="export" href="/activity-log/export">' in html
    assert "<button data-action" not in html      # no button posts nowhere on this page
