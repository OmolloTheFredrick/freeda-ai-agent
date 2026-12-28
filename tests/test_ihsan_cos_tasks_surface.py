"""The CoS tasks page: amber band, the one-time card, board pack, coming up."""
from datetime import date

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.cos_tasks import (
    CoSExtras, SETUP_GOVERNANCE, SETUP_RESTRUCTURE, render_cos_tasks, validate_cos_html,
)

TODAY = date(2026, 1, 5)


def scan_with(items):
    return run_scan(items, ChaseService(), TODAY)


def test_empty_page_keeps_the_contract():
    html = render_cos_tasks(scan_with([]))
    assert validate_cos_html(html) == []


def test_one_time_card_has_both_groups_and_progress():
    html = render_cos_tasks(scan_with([]), CoSExtras(setup_progress=0.4))
    assert 'data-one-time="true"' in html
    assert 'value="40"' in html
    for step in SETUP_RESTRUCTURE[:2] + SETUP_GOVERNANCE[:2]:
        assert step in html
    assert "terms of reference for the audit and risk committee" in html


def test_one_time_card_disappears_when_done():
    html = render_cos_tasks(scan_with([]), CoSExtras(setup_done=True))
    assert 'data-card="setting-up-ihsan"' not in html


def test_amber_never_becomes_a_status_on_this_page():
    # the band is amber; nothing else may be
    html = render_cos_tasks(scan_with([]))
    assert html.count("#EF9F27") == 1


def test_board_meeting_and_pack_progress():
    extras = CoSExtras(next_board_meeting="19 January", board_pack_progress="papers 4 of 9 started")
    html = render_cos_tasks(scan_with([]), extras)
    assert "19 January" in html and "papers 4 of 9 started" in html


def test_coming_up_lines_with_counts():
    extras = CoSExtras(compliance={"due": 3, "actions": 5, "overdue": 1},
                       payments_waiting_signatories=2, contracts_ending_60=4)
    html = render_cos_tasks(scan_with([]), extras)
    assert "Compliance (3 due · 5 actions · 1 overdue)" in html
    assert "2 payments waiting for signatories" in html
    assert "4 contracts ending in 60 days" in html


def test_critical_examples_from_the_spec_render():
    filing = Item(item_id="f", function="governance", type_label="alert",
                  title="a filing about to be missed", urgency="critical", needs_ceo=True)
    html = render_cos_tasks(scan_with([filing]))
    assert "a filing about to be missed" in html
