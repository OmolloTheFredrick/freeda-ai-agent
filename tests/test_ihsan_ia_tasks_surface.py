"""The IA tasks page: memo route dots, first-100-days, capital raising card."""
from datetime import date

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.ia_tasks import IAExtras, render_ia_tasks, validate_ia_html

TODAY = date(2026, 1, 5)


def scan_with(items):
    return run_scan(items, ChaseService(), TODAY)


def ia_item(iid, urgency="routine", **kw):
    kw.setdefault("type_label", "decision")
    kw.setdefault("title", iid)
    return Item(item_id=iid, function="investments", urgency=urgency, **kw)


def test_empty_page_keeps_the_contract():
    html = render_ia_tasks(scan_with([]))
    assert validate_ia_html(html) == []


def test_route_is_six_dots_with_the_current_step_labelled():
    html = render_ia_tasks(scan_with([]), IAExtras(memo_step=3))
    assert html.count('class="dot"') == 6
    assert 'data-step="3" data-state="current"' in html
    assert 'data-step="2" data-state="done"' in html
    assert 'data-step="4" data-state="todo"' in html
    assert "Step 3 of 6: Adeso CFO review" in html
    assert "deal meeting, or the next quarterly meeting" in html


def test_watch_list_links_to_business_performance():
    html = render_ia_tasks(scan_with([]), IAExtras(watch_list_count=2))
    assert "On watch list: 2" in html
    assert 'data-link="business-performance"' in html


def test_capital_raising_card_lines():
    extras = IAExtras(capital_raising={"next-pledge": "Jan 20", "proposals-out": 3,
                                       "pledges-not-received": 1})
    html = render_ia_tasks(scan_with([]), extras)
    assert "next pledge payment Jan 20" in html
    assert "3 proposals out" in html
    assert "1 pledges not yet received" in html


def test_items_grouped_critical_important():
    items = [ia_item("deal red flag", urgency="critical", needs_ceo=True),
             ia_item("memo to approve", urgency="important", needs_ceo=True)]
    html = render_ia_tasks(scan_with(items))
    assert "deal red flag" in html and "memo to approve" in html
    assert "Critical 1" in html
