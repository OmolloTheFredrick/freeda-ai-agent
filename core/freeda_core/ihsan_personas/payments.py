"""Payments and vetting — the no-vetting-no-payment machinery.

Workflows §6/§7 and Build List §13: every person and organisation is checked
before Ihsan works with them or pays them; vetting repeats every year, or
sooner if an owner or bank account changes. The agent prepares and checks,
never approves, never enters anything at the bank, never signs. The release
rules are structural: two of the three signatories, nobody both approves and
releases the same payment, and the Adeso CFO is never a signatory. Bank-detail
changes are treated as possible fraud until confirmed by phone on a number
already on file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable

# Build List §13 / Workflows §7: the checks each entity kind requires.
VETTING_CHECKS: dict[str, tuple[str, ...]] = {
    "funder": ("sanctions", "money-laundering", "source-of-funds", "owners"),
    "co-investor": ("sanctions", "money-laundering", "source-of-funds", "owners"),
    "partner": ("sanctions", "owners", "court-records", "reputation"),
    "vendor": ("sanctions", "registration", "tax-compliance", "owners", "links-to-board-or-staff"),
    "consultant": ("sanctions", "references", "qualifications", "declaration-of-interest"),
    "staff": ("references", "qualifications", "sanctions"),
    "payment-channel": ("licence", "sanctions"),
}

VETTING_VALIDITY = timedelta(days=365)

SIGNATORIES = frozenset({"ceo", "investment-committee-chair", "board-chair"})
# Workflows §6: the Adeso CFO is not a signatory — ever.


@dataclass
class VettingRecord:
    """One vetting outcome for one entity."""

    entity: str
    kind: str  # a key of VETTING_CHECKS
    checks_passed: tuple[str, ...]
    cleared_on: date
    # owner or bank-account change invalidates immediately, whatever the date
    invalidated_reason: str | None = None

    def missing_checks(self) -> tuple[str, ...]:
        required = VETTING_CHECKS.get(self.kind, ())
        return tuple(c for c in required if c not in self.checks_passed)

    def is_valid(self, today: date) -> bool:
        if self.invalidated_reason is not None:
            return False
        if self.missing_checks():
            return False
        return today < self.cleared_on + VETTING_VALIDITY

    def invalidate(self, reason: str) -> None:
        """An owner or bank-account change ends validity on the spot."""
        self.invalidated_reason = reason


@dataclass
class PaymentBlock:
    """One reason a payment cannot proceed, with the spec rule behind it."""

    rule: str
    detail: str


@dataclass
class PaymentRequest:
    """A payment the agent has prepared and is checking."""

    payment_id: str
    payee: str
    payee_kind: str
    amount: float
    currency: str
    vetting: VettingRecord | None = None
    on_approved_supplier_list: bool = False
    invoice_matches_order: bool = False
    invoice_matches_delivery: bool = False
    order_exists: bool = False
    bank_details_changed_recently: bool = False
    bank_details_confirmed_by_phone: bool = False


def check_payment(payment: PaymentRequest, today: date) -> list[PaymentBlock]:
    """The automated vetting check in the payments route. Every block must be
    resolved before the payment can even enter its approval route — no vetting,
    no payment, and there is no override path for the agent."""
    blocks: list[PaymentBlock] = []
    if payment.vetting is None:
        blocks.append(PaymentBlock("no-vetting-no-payment",
                                   f"{payment.payee} has never been vetted"))
    elif not payment.vetting.is_valid(today):
        if payment.vetting.invalidated_reason:
            detail = f"vetting invalidated: {payment.vetting.invalidated_reason}"
        elif payment.vetting.missing_checks():
            detail = "missing checks: " + ", ".join(payment.vetting.missing_checks())
        else:
            detail = "vetting expired — the yearly repeat is due"
        blocks.append(PaymentBlock("no-vetting-no-payment",
                                   f"{payment.payee}: {detail}"))
    if payment.payee_kind in ("vendor",) and not payment.on_approved_supplier_list:
        blocks.append(PaymentBlock("approved-supplier-list",
                                   "a supplier not on the approved list cannot be paid"))
    if payment.order_exists:
        if not (payment.invoice_matches_order and payment.invoice_matches_delivery):
            blocks.append(PaymentBlock("invoice-matching",
                                       "invoice does not match the order and delivery — "
                                       "this needs the CEO's decision, not payment"))
    if payment.bank_details_changed_recently and not payment.bank_details_confirmed_by_phone:
        blocks.append(PaymentBlock("possible-fraud",
                                   "bank details changed: confirm by phone on a number "
                                   "already on file before any payment"))
    return blocks


@dataclass
class ReleasePlan:
    """Who approves and who releases a payment."""

    approver: str  # ceo, or board-chair while the CEO is away
    signatories: tuple[str, ...]  # exactly two of the three


def validate_release(plan: ReleasePlan) -> list[str]:
    """The structural signatory rules. Returns violations; empty means sound.

    Workflows §6, read closely: any two of the three signatories release —
    normally the CEO plus one chair, so in the normal case the CEO does both
    approve and release; that is accepted because she is the executive. The
    separation rule governs the chairs: while the CEO is away the board chair
    approves and the committee chair *only* signs, so no chair both approves
    and releases the same payment. OPEN CLIENT DECISION: when the CEO is away
    and the board chair approves, the only compliant pair is CEO + committee
    chair — yet the CEO is away. How the unreachable-CEO case is meant to work
    (the two chairs together, per the same paragraph, contradicts the separation
    rule) is for the client to confirm; until then this module enforces the
    stricter reading and flags the conflict rather than resolving it silently.
    """
    violations: list[str] = []
    for signatory in plan.signatories:
        if signatory not in SIGNATORIES:
            violations.append(f"{signatory} is not one of the three signatories")
    if len(set(plan.signatories)) != 2 or len(plan.signatories) != 2:
        violations.append("exactly two signatories must release a payment")
    if plan.approver == "board-chair":
        if "board-chair" in plan.signatories:
            violations.append("the approving chair never releases the same payment")
        if "investment-committee-chair" not in plan.signatories:
            violations.append("while the CEO is away the committee chair signs")
    elif plan.approver == "ceo":
        pass  # the CEO normally approves and co-releases; that is the design
    else:
        violations.append("only the CEO approves payments — the board chair while she is away")
    return violations
