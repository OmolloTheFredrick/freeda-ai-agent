"""The variance and expiry arithmetic — the thresholds as pure functions.

The spec fixes the numbers and the settings table shows them to the CEO:
budget variance explained past 10%, reforecast triggered past 15%, a
milestone 2 weeks late escalates, the watch list takes a deal 15% below plan
two months running or under 3 months of cash, travel documents warn at 6
months to expiry and under 4 blank pages. The data these read will one day
come from the ERP; the arithmetic is not the ERP's — it is the spec's, so it
lives here, testable without the ERP existing.
"""
from __future__ import annotations

from datetime import date

# the spec's numbers — each is also a row in the settings table
BUDGET_VARIANCE_EXPLAINED_AT = 0.10
REFORECAST_TRIGGERED_AT = 0.15
MILESTONE_LATE_WEEKS = 2
WATCH_LIST_VARIANCE = 0.15
WATCH_LIST_CONSECUTIVE_MONTHS = 2
WATCH_LIST_CASH_MONTHS = 3
PASSPORT_EXPIRY_WARN_MONTHS = 6
PASSPORT_MIN_BLANK_PAGES = 4


def budget_variance(plan: float, actual: float) -> dict:
    """Variance with both numbers and what it triggers. Plan zero with any
    spend is over budget entirely — dividing by nothing must not hide it."""
    if plan == 0:
        over = actual > 0
        return {"plan": plan, "actual": actual, "variance_pct": None if not over else 100.0,
                "explain": over, "reforecast": over,
                "note": "spend against a zero line is a finding, not a variance"}
    variance = (actual - plan) / plan
    return {"plan": plan, "actual": actual,
            "variance_pct": round(variance * 100, 1),
            "explain": variance > BUDGET_VARIANCE_EXPLAINED_AT,
            "reforecast": variance > REFORECAST_TRIGGERED_AT}


def milestone_status(due: date, done: bool, today: date) -> dict:
    """A milestone 2 weeks past due escalates; before that it is chased.
    Done is done — lateness is not rewritten history."""
    if done:
        return {"state": "done", "escalate": False}
    days_late = (today - due).days
    return {"state": "late" if days_late > 0 else "open",
            "days_late": max(days_late, 0),
            "chase": 0 < days_late <= MILESTONE_LATE_WEEKS * 7,
            "escalate": days_late > MILESTONE_LATE_WEEKS * 7}


def watch_list_entry(monthly_variances: list[float], months_of_cash: float | None) -> dict:
    """What puts a deal on the watch list — the trigger, not the mood.
    15% below plan two months running, or under 3 months of cash. Either
    suffices; neither is a judgement call."""
    variances = [v for v in monthly_variances if v is not None]
    consecutive = 0
    worst_run = 0
    for v in variances:
        if v <= -WATCH_LIST_VARIANCE:
            consecutive += 1
            worst_run = max(worst_run, consecutive)
        else:
            consecutive = 0
    below_plan = worst_run >= WATCH_LIST_CONSECUTIVE_MONTHS
    cash_low = months_of_cash is not None and months_of_cash < WATCH_LIST_CASH_MONTHS
    reasons = []
    if below_plan:
        reasons.append(f"{worst_run} consecutive months more than 15% below plan")
    if cash_low:
        reasons.append(f"under {WATCH_LIST_CASH_MONTHS} months of cash")
    return {"on_watch_list": bool(reasons), "reasons": reasons}


def travel_document_alerts(passport_expiry: date, blank_pages: int, today: date) -> list[dict]:
    """Passport warnings before they become stranded travel: 6 months to
    expiry (many destinations demand it) and fewer than 4 blank pages."""
    alerts = []
    months_left = (passport_expiry.year - today.year) * 12 + (passport_expiry.month - today.month)
    if passport_expiry <= today:
        alerts.append({"kind": "passport-expired", "severity": "critical",
                       "detail": "the passport has expired — no travel document, no travel"})
    elif months_left < PASSPORT_EXPIRY_WARN_MONTHS:
        alerts.append({"kind": "passport-expiring", "severity": "important",
                       "detail": f"passport expires in {months_left} months — under the 6-month line"})
    if blank_pages < PASSPORT_MIN_BLANK_PAGES:
        alerts.append({"kind": "passport-pages", "severity": "important",
                       "detail": f"{blank_pages} blank pages — under the 4-page minimum"})
    return alerts
