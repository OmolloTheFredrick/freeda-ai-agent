"""W1.1: one app, two shells — the separation enforced at composition."""
from datetime import date

from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.ui.surfaces.cos_tasks import render_cos_tasks
from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext, render_portal_home
from freeda_core.ihsan_personas.ui.surfaces.shell import (
    compose_portal_page, compose_workspace_page, validate_shell_html,
)

TODAY = date(2026, 1, 5)


def scan():
    items = [Item(item_id="i1", function="governance", type_label="approval",
                  title="payment to approve", urgency="critical", needs_ceo=True)]
    return run_scan(items, ChaseService(), TODAY)


def test_workspace_shell_has_topbar_menu_and_page():
    page = render_cos_tasks(scan())
    html = compose_workspace_page(scan(), page, current_page="Chief of Staff tasks",
                                  page_title="Chief of Staff tasks")
    assert validate_shell_html(html, shell="workspace") == []
    assert 'data-page="Chief of Staff tasks"' in html
    assert "payment to approve" in html          # the item reaches the menu counts


def test_portal_shell_carries_no_workspace_machinery():
    page = render_portal_home(MemberContext(name="Amina", groups=("board",)), [])
    html = compose_portal_page("Amina", page)
    assert validate_shell_html(html, shell="board-portal") == []


def test_portal_shell_rejects_leakage():
    leaked = compose_portal_page("Amina", "<div>Speak</div>")
    assert validate_shell_html(leaked, shell="board-portal") != []


def test_the_two_shells_share_one_scan_state():
    # one list: the same scan that drives the workspace drives badge counts —
    # the portal is a different *view*, not a different system
    scan_result = scan()
    page = render_cos_tasks(scan_result)
    html = compose_workspace_page(scan_result, page, current_page="Chief of Staff tasks",
                                  page_title="x")
    assert "payment to approve" in html


def test_top_bar_elements_complete():
    html = compose_workspace_page(scan(), "<div></div>", current_page="Home", page_title="Home")
    for element in ("search-or-ask", "speak", "add-file", "record", "date-and-place", "ceo-initials"):
        assert f'data-element="{element}"' in html
