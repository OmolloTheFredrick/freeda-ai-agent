"""Every menu subpage is a reachable route — reachability, not volume."""
from datetime import date

from freeda_core.ihsan_personas.ui.surfaces.subpage import subpage_registry, render_subpage_frame
from freeda_core.ihsan_personas.ui.surfaces.menu import MENU


def test_exactly_75_subpages_are_routable():
    assert len(subpage_registry()) == 75


def test_registry_covers_every_menu_subpage():
    covered = {(r["function"], r["entry"], r["subpage"]) for r in subpage_registry().values()}
    expected = set()
    for function, entries in MENU.items():
        for label, subpages in entries:
            for sub in subpages:
                expected.add((function, label, sub))
    assert covered == expected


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
