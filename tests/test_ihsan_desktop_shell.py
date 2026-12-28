"""P1 desktop shell: trees, breadcrumbs, working filters — structural pins."""
from freeda_core.ihsan_personas.ui.surfaces.chrome import sidebar, breadcrumb, chromify


def test_sidebar_links_all_75_subpages():
    from freeda_core.ihsan_personas.ui.surfaces.subpage import subpage_registry
    html = sidebar("/")
    missing = [path for path in subpage_registry() if f'href="{path}"' not in html]
    assert not missing, f"sidebar does not link: {missing[:3]}"


def test_sidebar_preopens_the_tree_of_the_current_page():
    html = sidebar("/p/my-office/travel-expenses/trips")
    assert '<details class="nav-tree" open data-function="my-office">' in html
    # the other two trees stay folded
    assert '<details class="nav-tree" open data-function="investments">' not in html


def test_sidebar_marks_the_current_subpage():
    html = sidebar("/p/my-office/travel-expenses/trips")
    assert 'nav-sub nav-current' in html


def test_backup_approver_footer_present():
    assert "Backup approver: committee chair" in sidebar("/")


def test_breadcrumb_trail_on_subpages():
    html = breadcrumb("/p/my-office/travel-expenses/trips")
    assert "Home" in html and "My office (EA)" in html
    assert "Travel and expenses" in html and "<strong>Trips</strong>" in html


def test_breadcrumb_empty_on_home():
    assert breadcrumb("/") == ""


def test_filters_have_behaviour():
    js = open("core/freeda_core/ihsan_personas/ui/static/ihsan.js").read()
    assert "data-filter" in js and "data-urgency" in js


def test_filter_boxes_carry_data_attributes():
    # the band boxes the mockup draws must carry data-filter for the behaviour
    from freeda_core.ihsan_personas.ui.surfaces.ea_tasks import render_ea_tasks
    from freeda_core.ihsan_personas.scan_cycle import run_scan
    from freeda_core.ihsan_personas.chases import ChaseService
    from datetime import date
    html = render_ea_tasks(run_scan([], ChaseService(), date(2026, 12, 28)))
    assert 'data-filter="critical"' in html and 'data-filter="all"' in html


def test_item_rows_carry_urgency_for_filtering():
    from freeda_core.ihsan_personas.ui.surfaces.itemrow import render_item_row
    from freeda_core.ihsan_personas.items import Item
    from datetime import date
    item = Item(item_id="t1", function="my-office", type_label="approval",
                title="x", urgency="critical", explanation="why", source="Email")
    html = render_item_row(item, date(2026, 12, 28))
    assert 'data-urgency="critical"' in html
    assert "why" in html and "Email" in html


def test_search_hints_are_page_contextual():
    from freeda_core.ihsan_personas.ui.surfaces.chrome import hint_for, top_bar
    assert "payroll" in hint_for("/cos")
    assert "new company" in hint_for("/p/governance/companies/new-companies")
    assert "signed in" in hint_for("/p/governance/board-and-committees/board-portal")
    html = top_bar(hint=hint_for("/cos"))
    assert "Is the December payroll ready?" in html
