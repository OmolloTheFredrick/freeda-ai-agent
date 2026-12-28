"""W8.4: the vetting surface — per-category checks, validity, invalidation."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.payments import VettingRecord
from freeda_core.ihsan_personas.ui.surfaces.vetting import (
    render_vetting_card, render_vetting_page, validate_vetting_html,
)

TODAY = date(2026, 1, 19)


def record(**kw):
    kw.setdefault("entity", "Durdur Water")
    kw.setdefault("kind", "vendor")
    kw.setdefault("checks_passed", ("sanctions", "registration", "tax-compliance",
                                    "owners", "links-to-board-or-staff"))
    kw.setdefault("cleared_on", TODAY - timedelta(days=60))
    return VettingRecord(**kw)


def test_page_holds_the_contract():
    assert validate_vetting_html(render_vetting_page([record()], TODAY)) == []


def test_every_required_check_listed_with_its_pass_state():
    html = render_vetting_card(record(checks_passed=("sanctions",)), TODAY)
    assert 'data-check="sanctions" data-passed="true"' in html
    assert 'data-check="registration" data-passed="false"' in html
    assert 'data-check="links-to-board-or-staff" data-passed="false"' in html


def test_each_category_shows_its_own_check_list():
    consultant = record(entity="A. Consultant", kind="consultant",
                        checks_passed=("sanctions", "references", "qualifications", "declaration-of-interest"))
    html = render_vetting_card(consultant, TODAY)
    assert "declaration-of-interest" in html
    assert "tax-compliance" not in html   # not a consultant check


def test_incomplete_vetting_is_not_valid():
    html = render_vetting_card(record(checks_passed=("sanctions",)), TODAY)
    assert 'data-valid="false"' in html
    assert "no vetting, no payment" in html


def test_invalidation_is_visible_and_critical():
    r = record()
    r.invalidate("bank account changed")
    html = render_vetting_card(r, TODAY)
    assert "invalidated" in html and "bank account changed" in html
    assert "vetting must be redone" in html


def test_expired_vetting_is_not_valid():
    html = render_vetting_card(record(cleared_on=TODAY - timedelta(days=400)), TODAY)
    assert 'data-valid="false"' in html
