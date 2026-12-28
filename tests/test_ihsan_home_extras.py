"""Home page extras: the greeting, right column, waiting on others."""
from datetime import date, time, timedelta

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.home import (
    HomeExtras, greeting_word, render_home, render_waiting_on_others,
)

TODAY = date(2026, 1, 5)


def scan_with(items):
    return run_scan(items, ChaseService(), TODAY)


def item(iid, needs_ceo=True, urgency="important", **kw):
    kw.setdefault("function", "governance")
    kw.setdefault("type_label", "decision")
    kw.setdefault("title", iid)
    return Item(item_id=iid, needs_ceo=needs_ceo, urgency=urgency, **kw)


def test_the_greeting_counts_need_you_and_critical():
    scan = scan_with([item("a"), item("b", urgency="critical"), item("c", needs_ceo=False)])
    html = render_home(scan, HomeExtras(now=time(9, 0)))
    assert "Good morning. 2 things need you, 2 of them today" in html


def test_greeting_follows_the_time_of_day():
    assert greeting_word(time(9)) == "morning"
    assert greeting_word(time(14)) == "afternoon"
    assert greeting_word(time(19)) == "evening"


def test_no_critical_means_no_critical_clause():
    scan = scan_with([item("a")])
    html = render_home(scan)
    assert "1 things need you" in html
    assert "critical" not in html.split("greeting")[1].split("</p>")[0]


def test_briefing_card_with_listen_link_and_speak_reminder():
    html = render_home(scan_with([]))
    assert 'data-card="daily-briefing"' in html
    assert "Listen to the briefing" in html
    assert "Talk me through my day" in html
    # the listen link is never a microphone
    assert html.count('data-mic="true"') == 0


def test_todays_meetings_with_briefing_notes():
    extras = HomeExtras(todays_meetings=[{"time": "10:00", "title": "Durdur call",
                                          "note": "they owe the Q4 figures"}])
    html = render_home(scan_with([]), extras)
    assert "Durdur call" in html and "they owe the Q4 figures" in html


def test_board_portal_line_opens_the_portal():
    extras = HomeExtras(portal_unread=3, portal_urgent=0)
    html = render_home(scan_with([]), extras)
    assert "3 unread messages, none urgent" in html
    assert 'data-open="board-portal"' in html


def test_key_numbers_each_open_their_page():
    extras = HomeExtras(key_numbers={"deals in pipeline": 7, "on watch list": 2})
    html = render_home(scan_with([]), extras)
    assert "deals in pipeline: 7" in html
    assert html.count('data-open="key-number"') == 2


def test_waiting_on_others_shows_only_late_or_this_week():
    this_week = item("w1", status="waiting-on", due=TODAY + timedelta(days=3), lead="the ministry")
    next_month = item("w2", status="waiting-on", due=TODAY + timedelta(days=30))
    late = item("w3", status="waiting-on", due=TODAY - timedelta(days=2))
    scan = scan_with([this_week, next_month, late])
    html = render_home(scan)
    assert 'data-panel="waiting-on-others"' in html
    panel = html.split('data-panel="waiting-on-others"')[1].split("</section>")[0]
    assert "w1" in panel and "w3" in panel
    assert "w2" not in panel         # due later than this week: not in the home panel
    assert "w2" in html              # but it still lives in the main list — it needs her
    assert 'data-late="true"' in html
    assert "full list" in html


def test_no_waiting_items_means_no_panel():
    html = render_home(scan_with([item("plain")]))
    assert 'data-panel="waiting-on-others"' not in html
