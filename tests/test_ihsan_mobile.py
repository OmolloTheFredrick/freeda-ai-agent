"""Mobile web views: the workspace bottom bar, the portal tab bar."""
from datetime import date

from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.chases import ChaseService
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.ui.surfaces.mobile_workspace import render_mobile_home
from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext, render_portal_home


def scan_with_items():
    items = [Item(item_id="m1", function="my-office", type_label="approval",
                  title="Supplier payment", urgency="critical", needs_ceo=True, due=date(2026, 12, 28))]
    return run_scan(items, ChaseService(), date(2026, 12, 28))


def test_workspace_bottom_bar_is_the_spec_four():
    html = render_mobile_home(scan_with_items())
    bar = html[html.index('data-bar="workspace"'):]
    for entry in ("Home", "Speak", "Record", "More"):
        assert entry in bar


def test_mobile_items_carry_the_function_colour_strip():
    html = render_mobile_home(scan_with_items())
    assert "--c:#1d5fb0" in html          # my-office blue strip


def test_mobile_shows_the_real_scan_counts():
    html = render_mobile_home(scan_with_items())
    assert "need you" in html and "Supplier payment" in html


def test_portal_bottom_tab_bar_is_the_spec_five():
    member = MemberContext(name="Amina", groups=("board",), unread_messages=4)
    html = render_portal_home(member, [])
    bar = html[html.index('class="ptab"'):]
    for entry in ("Home", "Meetings", "Documents", "Messages", "Members"):
        assert entry in bar


def test_portal_tab_bar_marks_the_current_tab():
    member = MemberContext(name="Amina", groups=("board",))
    html = render_portal_home(member, [])
    assert '<a href="/portal" class="on">Home</a>' in html


def test_the_phone_uses_the_viewport_meta():
    html = render_mobile_home(scan_with_items())
    assert 'name="viewport" content="width=device-width,initial-scale=1"' in html


def test_mobile_never_leaks_agent_chrome_it_does_not_own():
    # the phone workspace owns Speak and Record as bottom-bar entries;
    # the desktop chrome sidebar does not exist here
    html = render_mobile_home(scan_with_items())
    assert "chrome-sidebar" not in html and "chrome-topbar" not in html


def test_server_serves_m():
    from freeda_core.ihsan_personas.ui.server import build_demo_loop
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        loop = build_demo_loop(Path(d), date(2026, 12, 28))
        scan = loop.tick(date(2026, 12, 28))
        html = render_mobile_home(scan)
        assert 'data-surface="mobile-workspace"' in html
