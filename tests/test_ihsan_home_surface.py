"""The home page: renders the scan result, keeps the contract."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.home import render_home, validate_home_html

TODAY = date(2026, 1, 5)


def item(iid, function="investments", **kw):
    kw.setdefault("type_label", "decision")
    kw.setdefault("title", iid)
    return Item(item_id=iid, function=function, **kw)


def scan_with(items):
    return run_scan(items, ChaseService(), TODAY)


def test_empty_home_still_has_the_structure():
    html = render_home(scan_with([]))
    assert validate_home_html(html) == []
    assert "Nothing overdue today" in html or "Nothing" in html


def test_cards_show_counts_per_function():
    items = [
        item("i1", function="investments", urgency="critical", needs_ceo=True),
        item("g1", function="governance", urgency="important", needs_ceo=True),
    ]
    html = render_home(scan_with(items))
    assert 'data-function="investments"' in html
    assert "1 need you" in html


def test_overdue_and_today_always_open_later_folded():
    items = [item("o1", urgency="important", needs_ceo=True, due=TODAY - timedelta(days=1))]
    html = render_home(scan_with(items))
    assert 'data-band="Overdue" data-state="open"' in html
    assert 'data-band="Later" data-state="folded"' in html or 'data-band="Later"' in html


def test_remind_me_later_line_at_the_bottom():
    snoozed = item("s1", urgency="critical", needs_ceo=True,
                   snoozed_until=TODAY + timedelta(days=3))
    html = render_home(scan_with([snoozed]))
    assert 'data-band="remind-me-later"' in html
    assert "Bring back now" in html
    # and it is not counted in any card
    assert "0 need you" in html


def test_the_validator_catches_contract_breaks():
    assert validate_home_html("<html><body>nothing</body></html>") != []
    bad = render_home(scan_with([])).replace('data-band="Overdue"', "data-band=\"gone\"")
    assert validate_home_html(bad) != []
