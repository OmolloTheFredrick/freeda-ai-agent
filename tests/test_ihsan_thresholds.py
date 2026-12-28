"""The threshold arithmetic and the cadence wiring for the spec's alert rules."""
from datetime import date

from freeda_core.ihsan_personas.thresholds import (budget_variance, milestone_status,
                                                   travel_document_alerts, watch_list_entry)
from freeda_core.ihsan_personas.cadence import due_on


# ---- budget variance ----

def test_variance_explained_past_ten_percent():
    v = budget_variance(100_000, 112_000)
    assert v["variance_pct"] == 12.0
    assert v["explain"] and not v["reforecast"]


def test_reforecast_past_fifteen_percent():
    v = budget_variance(100_000, 116_000)
    assert v["explain"] and v["reforecast"]


def test_under_budget_is_neither():
    v = budget_variance(100_000, 95_000)
    assert not v["explain"] and not v["reforecast"]


def test_zero_plan_with_spend_is_a_finding_not_hidden():
    v = budget_variance(0, 5_000)
    assert v["reforecast"] and "finding" in v["note"]


# ---- milestones ----

def test_milestone_escalates_only_after_two_weeks():
    due = date(2026, 1, 1)
    assert not milestone_status(due, False, date(2026, 1, 14))["escalate"]   # day 13: chased
    assert milestone_status(due, False, date(2026, 1, 14))["chase"]
    assert milestone_status(due, False, date(2026, 1, 16))["escalate"]       # day 15: escalated


def test_done_milestones_never_escalate():
    assert not milestone_status(date(2026, 1, 1), True, date(2027, 1, 1))["escalate"]


# ---- watch list entry triggers ----

def test_two_consecutive_months_past_15_percent_puts_it_on_the_list():
    r = watch_list_entry([-0.05, -0.16, -0.18], months_of_cash=12)
    assert r["on_watch_list"] and any("consecutive" in x for x in r["reasons"])


def test_one_bad_month_is_not_a_pattern():
    assert not watch_list_entry([-0.20, -0.02], months_of_cash=12)["on_watch_list"]


def test_under_three_months_of_cash_alone_suffices():
    r = watch_list_entry([0.0], months_of_cash=2.5)
    assert r["on_watch_list"] and any("cash" in x for x in r["reasons"])


def test_a_non_consecutive_good_month_breaks_the_run():
    assert not watch_list_entry([-0.16, 0.01, -0.18], months_of_cash=12)["on_watch_list"]


# ---- travel documents ----

def test_passport_alerts_at_six_months_and_four_pages():
    alerts = travel_document_alerts(date(2026, 4, 1), 3, date(2026, 1, 1))
    kinds = {a["kind"] for a in alerts}
    assert kinds == {"passport-expiring", "passport-pages"}


def test_expired_passport_is_critical():
    alerts = travel_document_alerts(date(2025, 12, 1), 10, date(2026, 1, 1))
    assert any(a["kind"] == "passport-expired" and a["severity"] == "critical" for a in alerts)


def test_valid_documents_produce_silence():
    assert travel_document_alerts(date(2027, 6, 1), 10, date(2026, 1, 1)) == []


# ---- cadence wiring: contracts, insurance, expense claims ----

def test_contract_expiry_fires_exactly_at_sixty_days():
    anchors = {"contracts": [{"what": "site assessment consultant", "expiry": "2026-03-02"}]}
    jobs = due_on(date(2026, 1, 1), anchors=anchors)
    assert any(j.job == "contract-expiry-warning" for j in jobs)
    jobs_other = due_on(date(2026, 1, 2), anchors=anchors)
    assert not any(j.job == "contract-expiry-warning" for j in jobs_other)


def test_insurance_fires_exactly_at_thirty_days():
    anchors = {"insurance policies": [{"what": "Skyview", "renewal": "2026-01-31"}]}
    jobs = due_on(date(2026, 1, 1), anchors=anchors)
    assert any(j.job == "insurance-renewal-warning" for j in jobs)


def test_expense_claim_fires_at_fourteen_days_only_when_unfiled():
    anchors = {"trips": [{"what": "Dubai", "end": "2025-12-18", "claim filed": False}]}
    jobs = due_on(date(2026, 1, 1), anchors=anchors)
    assert any(j.job == "expense-claim-due" for j in jobs)
    anchors["trips"][0]["claim filed"] = True
    assert not any(j.job == "expense-claim-due" for j in due_on(date(2026, 1, 1), anchors=anchors))
