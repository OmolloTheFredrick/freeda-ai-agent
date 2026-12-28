"""The payroll and payments steppers — verbatim steps, honest empty states."""
from freeda_core.ihsan_personas.ui.subpage_content import (
    PAYROLL_STEPS, PAYMENT_STEPS, payroll_content, payments_content, enrichments,
)
from freeda_core.ihsan_personas.payment_pipeline import PIPELINE_STAGES
from datetime import date


def test_payroll_steps_are_the_build_list_six():
    assert PAYROLL_STEPS == ("Prepared", "Checked", "Approved", "Sent to finance",
                             "Released", "Paid and filed")


def test_payment_steps_are_the_kernel_four_never_retyped():
    assert PAYMENT_STEPS is PIPELINE_STAGES
    assert tuple(PAYMENT_STEPS) == ("prepared", "approved", "released", "paid-and-reconciled")


def test_payroll_page_is_honest_when_no_run_is_open(tmp_path):
    html = payroll_content(tmp_path)
    assert "stepper-track" in html
    assert "No payroll run is open" in html          # no fixture theatre
    assert 'data-state="in-progress"' not in html    # nothing pretends to be moving


def test_enrichment_paths_exist_in_the_registry(tmp_path):
    paths = enrichments(tmp_path, date(2026, 12, 28))
    from freeda_core.ihsan_personas.ui.surfaces.subpage import subpage_registry
    reg = subpage_registry()
    assert "/p/governance/people-hr/payroll" in paths and "/p/governance/people-hr/payroll" in reg
    assert "/p/governance/group-finance-after-the-erp/payments-to-approve" in paths


def test_portal_home_carries_pack_coming_up_and_updates():
    from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext, render_portal_home
    member = MemberContext(name="Amina", groups=("board",), papers_read=3, papers_total=6)
    html = render_portal_home(member, [])
    assert "Board pack" in html and "Read 3 of 6" in html
    assert "Coming up" in html and "Updates from Ihsan" in html
    assert "Reading reminder" in html
