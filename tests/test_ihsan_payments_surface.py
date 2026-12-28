"""The payments surface: vetting state, matching flags, signatory progress."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.payments import PaymentRequest, VettingRecord
from freeda_core.ihsan_personas.ui.surfaces.payments import (
    BLOCK_WORDING, render_payment_card, render_payments_page, validate_payments_html,
)

TODAY = date(2026, 1, 19)


def clean_vetting():
    return VettingRecord(entity="Daryeel", kind="vendor",
                         checks_passed=("sanctions", "registration", "tax-compliance",
                                        "owners", "links-to-board-or-staff"),
                         cleared_on=TODAY - timedelta(days=30))


def payment(**kw):
    kw.setdefault("payment_id", "p1")
    kw.setdefault("payee", "Daryeel Construction")
    kw.setdefault("payee_kind", "vendor")
    kw.setdefault("amount", 12500.0)
    kw.setdefault("currency", "USD")
    kw.setdefault("vetting", clean_vetting())
    kw.setdefault("on_approved_supplier_list", True)
    kw.setdefault("invoice_matches_order", True)
    kw.setdefault("invoice_matches_delivery", True)
    kw.setdefault("order_exists", True)
    return PaymentRequest(**kw)


def test_page_holds_the_contract():
    html = render_payments_page([(payment(), ())], TODAY)
    assert validate_payments_html(html) == []


def test_a_clean_payment_is_ready_not_blocked():
    html = render_payment_card(payment(), TODAY)
    assert 'data-state="ready for approval"' in html
    assert 'class="block"' not in html


def test_unvetted_payee_shows_the_rule_in_plain_words():
    p = payment(vetting=None)
    html = render_payment_card(p, TODAY)
    assert "not vetted — no vetting, no payment" in html
    assert 'data-state="blocked"' in html


def test_mismatched_invoice_needs_a_decision_not_payment():
    p = payment(invoice_matches_delivery=False)
    html = render_payment_card(p, TODAY)
    assert "needs the CEO&#x27;s decision, not payment" in html


def test_bank_detail_change_puts_the_supplier_on_hold():
    p = payment(bank_details_changed_recently=True)
    html = render_payment_card(p, TODAY)
    assert "payments to this supplier are on hold" in html
    assert "confirmed by phone on a number already on file" in html
    # phone confirmation lifts the hold text
    p2 = payment(bank_details_changed_recently=True, bank_details_confirmed_by_phone=True)
    assert "on hold" not in render_payment_card(p2, TODAY).split("fraud-hold")[0]


def test_signatory_progress_is_stepwise_never_one_word():
    html = render_payment_card(payment(), TODAY, signatories_done=("maker", "first signatory"))
    assert html.count('class="sig"') == 3
    assert 'data-step="maker" data-state="done"' in html
    assert 'data-step="second signatory" data-state="todo"' in html
    assert ">approved<" not in html


def test_the_page_never_releases():
    html = render_payments_page([(payment(), ())], TODAY)
    assert 'data-action="release"' not in html
    assert validate_payments_html(html + "Release now") != []


def test_every_kernel_rule_has_plain_wording():
    for rule in ("no-vetting-no-payment", "approved-supplier-list", "invoice-matching", "possible-fraud"):
        assert rule in BLOCK_WORDING
