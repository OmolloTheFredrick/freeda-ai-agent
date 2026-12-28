"""Wave-2 CoS core — payments, procurement, compliance/sharia, contracts,
related parties, audit preparation, governance framework.

The disciplines: payments are presented never released; procurement rules
are not obstacles to route around; sharia questions go to the sharia advisor,
not to the model's confidence; contracts are first drafts for lawyers;
related-party transactions are logged because they are legitimate, not
because they are suspicious; audit evidence is assembled, never manufactured.
"""
from __future__ import annotations

from typing import Any

from .payments import PaymentRequest, check_payment
from datetime import date as _date

CONFIDENTIAL = "confidential"


class HandlerError(ValueError):
    pass


def payments_to_approve_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.payments-to-approve: each payment presented with its blocks in plain
    words — the page never releases, and neither does this handler."""
    payments = []
    today = _date.fromisoformat(str(inputs.get("today") or "2026-12-28"))
    for raw in (inputs.get("payments") or []):
        payment = PaymentRequest(
            payment_id=str(raw.get("id", "")), payee=str(raw.get("payee", "")),
            payee_kind=str(raw.get("kind", "supplier")), amount=float(raw.get("amount", 0)),
            currency=str(raw.get("currency", "USD")), vetting=raw.get("vetting"),
            on_approved_supplier_list=bool(raw.get("on approved list")),
            invoice_matches_order=bool(raw.get("invoice matches order")),
            invoice_matches_delivery=bool(raw.get("invoice matches delivery")),
            order_exists=bool(raw.get("order exists")))
        blocks = check_payment(payment, today)
        payments.append({"id": payment.payment_id, "payee": payment.payee,
                         "amount": payment.amount, "blocks": [b.rule for b in blocks],
                         "ready": not blocks})
    return {"outputs": [
        {"name": "payments to approve", "type": "approval-batch", "classification": "restricted",
         "payments": payments,
         "note": "release happens at the bank — never here, never anywhere in this system"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def procurement_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.procurement: quotes compared like-for-like, conflicts declared,
    and no splitting a purchase into pieces to duck under a threshold —
    the splitting test is arithmetic, so arithmetic performs it."""
    purchase = inputs.get("purchase") or {}
    quotes = inputs.get("quotes") or []
    threshold = float(inputs.get("threshold") or 10_000)
    amount = float(purchase.get("amount") or 0)
    flags = []
    pieces = inputs.get("related purchases same supplier") or []
    if pieces and amount < threshold and sum(float(p.get("amount", 0)) for p in pieces) + amount >= threshold:
        flags.append({"code": "splitting-to-duck-threshold", "severity": "high",
                      "detail": "separate purchases to the same supplier together cross the threshold"})
    if len(quotes) < int(inputs.get("quotes required") or 3) and amount >= threshold:
        flags.append({"code": "insufficient-quotes", "severity": "high",
                      "detail": f"{len(quotes)} quotes for a purchase over {threshold:,.0f}"})
    if purchase.get("conflict of interest") and not purchase.get("conflict declared"):
        flags.append({"code": "undeclared-conflict", "severity": "critical"})
    return {"outputs": [
        {"name": "procurement comparison", "type": "table", "classification": CONFIDENTIAL,
         "quotes": quotes, "flags": flags,
         "note": "like-for-like comparison; the decision and the reasons for it are both recorded"}],
        "record_writes": [], "external_actions": [], "escalations": flags}


def compliance_policy_sharia_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.compliance-policy-sharia: policies drafted, lawyers review, and
    every sharia question is referred — the model reads the standards but
    does not issue rulings, because it cannot."""
    policy = str(inputs.get("policy") or "")
    sharia_questions = inputs.get("sharia questions") or []
    referrals = [{"question": q, "to": "sharia advisor",
                  "note": "referred, never answered here"} for q in sharia_questions]
    return {"outputs": [
        {"name": "policy draft", "type": "draft-document", "classification": CONFIDENTIAL,
         "policy": policy, "status": "draft — lawyer review before adoption"},
        {"name": "sharia referrals", "type": "referral-batch", "classification": CONFIDENTIAL,
         "referrals": referrals}],
        "record_writes": [], "external_actions": [], "escalations": []}


def contract_drafting_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.contract-drafting: first drafts from the approved templates, never
    final, never signed here — the lawyer's review is a stage, not a courtesy."""
    template = str(inputs.get("template") or "")
    if not template:
        raise HandlerError("contracts draft from approved templates — there is no blank-page contract")
    return {"outputs": [
        {"name": "contract first draft", "type": "draft-document", "classification": "restricted",
         "template": template, "terms": inputs.get("terms") or {},
         "status": "first draft — lawyer review, then approval, then signature by humans"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def related_party_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.related-party-log-grants-adeso: every grant to Adeso and every
    related-party transaction logged with its agreement — legitimacy lives
    in the open, or it does not live."""
    transactions = inputs.get("transactions") or []
    entries = []
    missing_agreements = []
    for t in transactions:
        entries.append({"parties": t.get("parties", ""), "amount": t.get("amount", 0),
                        "agreement": t.get("agreement", ""), "date": t.get("date", "")})
        if not t.get("agreement"):
            missing_agreements.append(t.get("parties", ""))
    return {"outputs": [
        {"name": "related-party log update", "type": "register-update", "classification": "restricted",
         "entries": entries, "missing_agreements": missing_agreements,
         "note": "logged because they are legitimate — the log is the legitimacy"}],
        "record_writes": [{"register": "related-party-log", "source_refs": ["transaction"],
                           "row": e} for e in entries],
        "external_actions": [],
        "escalations": [{"code": "transfer-without-signed-agreement", "parties": missing_agreements}]
        if missing_agreements else []}


def audit_preparation_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.audit-preparation: evidence assembled from what exists — nothing
    created, nothing backdated. An audit file that was manufactured for the
    audit is the finding."""
    requests = inputs.get("auditor requests") or []
    available = inputs.get("available evidence") or {}
    assembled, gaps = [], []
    for request in requests:
        key = str(request.get("item", ""))
        if key in available:
            assembled.append({"item": key, "evidence": available[key], "as_it_exists": True})
        else:
            gaps.append({"item": key, "note": "not on file — reported as missing, never reconstructed"})
    return {"outputs": [
        {"name": "audit evidence pack", "type": "evidence-pack", "classification": "restricted",
         "assembled": assembled, "gaps": gaps,
         "note": "assembled from what exists; gaps are disclosed, not filled"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def governance_framework_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.governance-framework: the framework is controlled data — board
    charter, committee terms, delegation of authority — versioned, dated,
    and changed only through approval."""
    documents = inputs.get("documents") or []
    unversioned = [d.get("title", "") for d in documents if not d.get("version")]
    return {"outputs": [
        {"name": "governance framework index", "type": "index", "classification": CONFIDENTIAL,
         "documents": documents, "unversioned": unversioned,
         "note": "every document versioned and dated; changes go through approval like everything else"}],
        "record_writes": [], "external_actions": [],
        "escalations": [{"code": "unversioned-governance-document", "documents": unversioned}]
        if unversioned else []}


def register_handlers(engine: Any) -> None:
    engine.register("cos.payments-to-approve", payments_to_approve_handler)
    engine.register("cos.procurement", procurement_handler)
    engine.register("cos.compliance-policy-sharia", compliance_policy_sharia_handler)
    engine.register("cos.contract-drafting", contract_drafting_handler)
    engine.register("cos.related-party-log-grants-adeso", related_party_handler)
    engine.register("cos.audit-preparation", audit_preparation_handler)
    engine.register("cos.governance-framework", governance_framework_handler)
