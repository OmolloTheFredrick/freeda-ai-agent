"""The EA tasks page: boxes, groups, routine folded, four right-column cards."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.ea_tasks import EAExtras, render_ea_tasks, validate_ea_html

TODAY = date(2026, 1, 5)


def item(iid, urgency="routine", **kw):
    kw.setdefault("type_label", "decision")
    kw.setdefault("title", iid)
    return Item(item_id=iid, function="my-office", urgency=urgency, **kw)


def scan_with(items):
    return run_scan(items, ChaseService(), TODAY)


def test_empty_page_keeps_the_contract():
    html = render_ea_tasks(scan_with([]))
    assert validate_ea_html(html) == []
    assert "Nothing critical today" in html


def test_counts_in_the_boxes_match_the_items():
    items = [item("c", urgency="critical", needs_ceo=True),
             item("i", urgency="important", needs_ceo=True),
             item("r1"), item("r2")]
    html = render_ea_tasks(scan_with(items))
    assert "Critical 1" in html and "Important 1" in html
    assert "All 4" in html


def test_routine_is_always_folded_with_a_show_button():
    html = render_ea_tasks(scan_with([item("r1")]))
    assert 'data-group="routine" data-state="folded"' in html
    assert '<button class="show">Show</button>' in html


def test_only_my_office_items_appear():
    # important items render with titles; routine ones fold to a count by design
    items = [item("mine", urgency="important", needs_ceo=True),
             Item(item_id="theirs", function="investments", type_label="decision",
                  title="not mine", urgency="important", needs_ceo=True)]
    html = render_ea_tasks(scan_with(items))
    assert "mine" in html and "not mine" not in html


def test_extras_render_timeline_drafting_and_cards():
    extras = EAExtras(
        timeline=[{"time": "9:00", "what": "daily briefing"},
                  {"time": "13:30", "what": "call with partner", "other_zone": "15:30 Dubai"}],
        being_drafted=[{"what": "letter to the bank", "signer": "the CEO", "ready": "today"}],
        asked_for=[{"what": "meeting with partner", "status": "waiting on their reply"}],
        inbox_summary={"drafts-ready": 3, "suspicious": 1},
        commitments={"you-owe": 4, "waiting": 7},
        coming_up=[{"what": "trip to Nairobi"}],
    )
    html = render_ea_tasks(scan_with([]), extras)
    assert "15:30 Dubai" in html  # the other side's local time
    assert "letter to the bank" in html and "the CEO" in html
    assert "waiting on their reply" in html
    assert "3 drafts ready" in html
    assert validate_ea_html(html) == []


def test_validator_catches_a_fifth_card():
    html = render_ea_tasks(scan_with([]))
    broken = html.replace("</aside>", '<div class="card" data-card="extra">x</div></aside>')
    assert validate_ea_html(broken) != []
