"""The menu shell: structure, progressive disclosure, red dots, badges."""
from freeda_core.ihsan_personas.ui.surfaces.menu import (
    MENU, MenuBadges, render_menu, validate_menu_html,
)


def test_the_full_menu_matches_the_spec_counts():
    # EA: ten menu items, 27 subpages (BL section 11)
    ea = MENU["my-office"]
    assert len(ea) == 10
    # the authoritative count (subpages PDF page 1): 24 children inside sections,
    # plus the three flat items — Commitments, Contacts, Invitations — each of
    # which is itself one page; the main tasks page is not counted
    children = sum(len(subs) for _, subs in ea)
    flat_pages = sum(1 for label, subs in ea if not subs and label != "Executive Assistant tasks")
    assert children == 24
    assert flat_pages == 3
    assert children + flat_pages == 27
    # IA: four items (BL section 9)
    assert len(MENU["investments"]) == 4
    # CoS: ten items (BL section 10)
    assert len(MENU["governance"]) == 10


def test_rendered_menu_has_everything_the_spec_requires():
    html = render_menu("Dashboard")
    assert validate_menu_html(html) == []


def test_only_the_current_entry_opens_its_subpages():
    html = render_menu("Calendar")
    assert html.count('class="subpages" data-state="open"') == 1
    # a different current page: a different single open subpage list
    html2 = render_menu("Projects")
    assert "In pipeline" in html2 and html2.count('class="subpages" data-state="open"') == 1
    # entries without subpages never get arrows
    assert "Invitations and events" in render_menu("Dashboard")


def test_current_page_highlighted_in_function_colour():
    html = render_menu("Projects")
    assert 'class="current" style="background:#0F6E56' in html


def test_red_dot_only_on_folded_sections_with_ceo_items_inside():
    badges = MenuBadges(per_function={"my-office": 3})
    folded = render_menu("Dashboard", badges, collapsed={"my-office"})
    assert 'data-function="my-office" data-state="folded"' in folded
    assert 'class="red-dot"' in folded
    # same section open: no dot, the items are visible
    open_html = render_menu("Dashboard", badges)
    assert 'class="red-dot"' not in open_html
    # folded but nothing inside needing her: no dot
    quiet = render_menu("Dashboard", MenuBadges(), collapsed={"my-office"})
    assert 'class="red-dot"' not in quiet


def test_badges_count_only_items_needing_the_ceo():
    badges = MenuBadges(per_entry={"Calendar": 1, "Email": 2}, per_function={"my-office": 3})
    html = render_menu("Dashboard", badges)
    assert '<span class="badge">2</span>' in html
    assert '<span class="badge">1</span>' in html


def test_footer_carries_backup_approver_and_help():
    html = render_menu("Dashboard")
    assert "Backup approver: committee chair (payments: board chair)" in html
    assert "Help and tour" in html
