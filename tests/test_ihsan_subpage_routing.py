"""Every menu subpage is a reachable route — reachability, not volume."""
from datetime import date

from freeda_core.ihsan_personas.ui.surfaces.subpage import subpage_registry, render_subpage_frame
from freeda_core.ihsan_personas.ui.surfaces.menu import MENU


def test_every_menu_subpage_and_entry_is_routable():
    # 75 subpages plus the 4 entries that have no subpages of their own —
    # the menu never dead-ends
    assert len(subpage_registry()) == 79


def test_registry_covers_every_menu_subpage():
    covered = {(r["function"], r["entry"], r["subpage"]) for r in subpage_registry().values()
               if r["subpage"]}
    expected = set()
    for function, entries in MENU.items():
        for label, subpages in entries:
            for sub in subpages:
                expected.add((function, label, sub))
    assert covered == expected


def test_entries_without_subpages_are_pages_in_their_own_right():
    entry_routes = {p for p, r in subpage_registry().items() if not r["subpage"]}
    expected = set()
    for function, entries in MENU.items():
        for label, subpages in entries:
            if not subpages and not label.endswith("tasks"):
                expected.add(f"/p/{function}/{label.lower().replace(' and ', ' ').replace(' ', '-')}")
    # slugify is the one place that owns slugs — compare through it instead
    from freeda_core.ihsan_personas.ui.surfaces.subpage import slugify
    expected = {f"/p/{function}/{slugify(label)}"
                for function, entries in MENU.items()
                for label, subpages in entries
                if not subpages and not label.endswith("tasks")}
    assert entry_routes == expected
    assert entry_routes == {"/p/governance/strategy-plans", "/p/my-office/commitments-follow-ups",
                            "/p/my-office/contacts", "/p/my-office/invitations-events"}


def test_the_sidebar_links_every_row():
    import re
    from freeda_core.ihsan_personas.ui.surfaces.chrome import sidebar
    html = sidebar("/p/my-office/contacts")
    assert "nav-plain" not in html, "a dead row — the menu never dead-ends"
    for route in ("/p/governance/strategy-plans", "/p/my-office/commitments-follow-ups",
                  "/p/my-office/contacts", "/p/my-office/invitations-events"):
        assert f'href="{route}"' in html
    hrefs = set(re.findall(r'href="([^"#]+)"', html))
    known = set(subpage_registry()) | {"/", "/ia", "/cos", "/ea", "/more",
                                       "/activity-log", "/settings"}
    assert not (hrefs - known), f"sidebar links nowhere: {hrefs - known}"


def test_no_route_collisions():
    paths = list(subpage_registry())
    assert len(paths) == len(set(paths))


def test_the_frame_is_honest_when_empty():
    html = render_subpage_frame("investments", "Projects", "In pipeline", [])
    assert "In pipeline" in html
    assert "fills from live data, not from fixture theatre" in html
    assert "What is this?" in html


def test_the_frame_lists_real_items_when_they_exist():
    from freeda_core.ihsan_personas.items import Item
    item = Item(item_id="x1", function="investments", type_label="alert",
                title="Land title dispute", needs_ceo=True)
    html = render_subpage_frame("investments", "Projects", "In pipeline", [item])
    assert "Land title dispute" in html
