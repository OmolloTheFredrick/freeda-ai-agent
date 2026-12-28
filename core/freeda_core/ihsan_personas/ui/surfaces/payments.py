"""The payments surface — the page over the payments kernel.

Workflows §6 and Procurement in the Build List: only matching invoices reach
Payments to approve; anything else needs the CEO's decision. Every payment
shows its vetting state, its matching state and — when it is blocked — the
rule blocking it, in plain words. Signatory progress reads as the maker and
the two-of-three releases, never as a single "approved". A payment under a
fraud hold says so; payments to that supplier stay on hold until the phone
confirmation on a number already on file.

The page never releases anything: release happens at the bank with personal
tokens, and this surface only ever shows state.
"""
from __future__ import annotations

from datetime import date
from html import escape

from ...payments import PaymentRequest, check_payment

# how each block reads in plain words — the rule id never shows raw
BLOCK_WORDING = {
    "no-vetting-no-payment": "not vetted — no vetting, no payment",
    "approved-supplier-list": "not on the approved supplier list",
    "invoice-matching": "invoice does not match — needs the CEO's decision, not payment",
    "possible-fraud": "bank details changed — on hold until confirmed by phone on a number already on file",
}

# the signatory steps in their fixed order (maker, then two of three release)
SIGNATORY_STEPS = ("maker", "first signatory", "second signatory")


def render_payment_card(payment: PaymentRequest, today: date,
                        signatories_done: tuple[str, ...] = ()) -> str:
    blocks = check_payment(payment, today)
    state = "blocked" if blocks else "ready for approval"
    block_rows = "".join(
        f'<li class="block" data-rule="{escape(b.rule)}">{escape(BLOCK_WORDING.get(b.rule, b.rule))}</li>'
        for b in blocks)
    blocks_html = f'<ul class="blocks">{block_rows}</ul>' if blocks else ""

    steps = "".join(
        f'<span class="sig" data-step="{escape(s)}" '
        f'data-state="{"done" if s in signatories_done else "todo"}">{escape(s)}</span>'
        for s in SIGNATORY_STEPS)

    hold = ('<p class="fraud-hold" data-critical="true">payments to this supplier are on hold</p>'
            if payment.bank_details_changed_recently and not payment.bank_details_confirmed_by_phone else "")

    return (f'<article class="payment-card" data-payment="{escape(payment.payment_id)}" '
            f'data-state="{state}">'
            f'<h3>{escape(payment.payee)}</h3>'
            f'<p class="amount">{escape(payment.currency)} {payment.amount:,.2f}</p>'
            f'<div class="signatories">{steps}</div>'
            f"{hold}{blocks_html}</article>")


def render_payments_page(payments: list[tuple[PaymentRequest, tuple[str, ...]]], today: date) -> str:
    cards = "".join(render_payment_card(p, today, sigs) for p, sigs in payments)
    return f"""<!doctype html>
<html><head><title>Ihsan — Payments</title></head>
<body data-surface="payments">
<header><h1>Payments</h1>
<p>Procurement buys; Group finance pays. Release happens at the bank — never here.</p></header>
<main>{cards}</main>
</body></html>"""


def validate_payments_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="payments"' not in html:
        violations.append("not the payments page")
    if "never here" not in html:
        violations.append("the no-release-here reminder is missing")
    # the page must never offer to release money
    for forbidden in ('data-action="release"', "Release now", "Pay now"):
        if forbidden in html:
            violations.append(f"payments are released at the bank with personal tokens: found '{forbidden}'")
    return violations
