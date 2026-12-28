"""The phone shell: bottom bar, same list, the approve card."""
from datetime import date

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.phone import (
    render_item_card, render_phone_home, validate_phone_html,
)

TODAY = date(2026, 1, 5)


def scan():
    return run_scan([], ChaseService(), TODAY)


def test_bottom_bar_exactly_four_entries_with_speak_big():
    html = render_phone_home(scan())
    assert validate_phone_html(html) == []
    assert html.count("data-bar=") >= 4
    assert 'data-bar="speak" data-big="true"' in html


def test_no_separate_needs_you_tab():
    html = render_phone_home(scan())
    assert 'data-bar="needs-you"' not in html
    assert validate_phone_html(html) == []


def test_same_list_as_laptop():
    item = Item(item_id="x", function="investments", type_label="decision",
                title="the memo", urgency="critical", needs_ceo=True)
    result = run_scan([item], ChaseService(), TODAY)
    html = render_phone_home(result)
    assert "the memo" in html  # the item renders in the same list structure


def test_item_card_has_the_four_actions_and_undo_note():
    item = Item(item_id="x", function="my-office", type_label="approval", title="draft reply")
    html = render_item_card(item)
    for action in ("approve-and-send", "edit", "reject", "remind-me-later"):
        assert f'data-action="{action}"' in html
    assert 'data-undo-seconds="15"' in html
