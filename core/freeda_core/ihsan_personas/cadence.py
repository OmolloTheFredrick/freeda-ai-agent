"""The cadence driver — schedules as executed time, not just correct logic.

Every rhythm in the spec exists as a rule somewhere: chases at 2–3 then 4–5
working days, escalation at 2+2+2, the briefing at 9:00 her local time,
access reviews quarterly, private comments deleted 30 days after the meeting,
receipts chased on days 3, 7, 12. Until now nothing fired them — a rule no
clock executes is a wish. This module is the clock's half: given a date, it
says what is due. Cron, a launchd job, or the server shell calls ``tick``;
the driver itself never sends anything — it produces the work, and the work
passes through the same gates as everything else.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass
class CadenceJob:
    job: str
    cadence: str              # daily | weekly | quarterly | date-driven
    detail: str = ""


def due_on(day: date, *, anchors: dict | None = None) -> list[CadenceJob]:
    """What fires on a given date. Pure: the same date always gives the same
    answer, so the whole year's rhythm is testable without waiting a year."""
    anchors = anchors or {}
    jobs: list[CadenceJob] = []

    # every working day: the scan, the briefing, the chase sweep
    jobs.append(CadenceJob("morning-scan", "daily", "items, chases, escalation — the heartbeat"))
    jobs.append(CadenceJob("daily-briefing", "daily", "9:00 her local time, wherever she is"))

    # weekly: the pipeline report lands Monday morning (weekday 0)
    if day.weekday() == 0:
        jobs.append(CadenceJob("weekly-pipeline-report", "weekly",
                               "including every stalled deal until it moves"))

    # quarterly access review: first working day of the quarter month
    if day.month in (1, 4, 7, 10) and day.day == 1:
        jobs.append(CadenceJob("quarterly-access-review", "quarterly",
                               "who can still reach what — access ends the day the role ends"))

    # date-driven rhythms, keyed off anchors the system remembers
    for meeting in anchors.get("meetings with private comments", []):
        deletion = date.fromisoformat(meeting["date"]) if isinstance(meeting["date"], str) else meeting["date"]
        from datetime import timedelta
        if deletion + timedelta(days=30) == day:
            jobs.append(CadenceJob("delete-private-comments", "date-driven",
                                   f"private comments from {meeting.get('title', 'meeting')} — 30 days, gone"))
    for trip in anchors.get("trips", []):
        end = date.fromisoformat(trip["end"]) if isinstance(trip["end"], str) else trip["end"]
        days_since = (day - end).days
        if days_since in (3, 7, 12) and trip.get("receipts missing"):
            jobs.append(CadenceJob("chase-receipts", "date-driven",
                                   f"receipt reminder {days_since} for {trip.get('what', 'trip')}"))
    # contracts ending: the 60-day warning, once, on the day
    for contract in anchors.get("contracts", []):
        expiry = date.fromisoformat(contract["expiry"]) if isinstance(contract["expiry"], str) else contract["expiry"]
        if (expiry - day).days == 60:
            jobs.append(CadenceJob("contract-expiry-warning", "date-driven",
                                   f"{contract.get('what', 'contract')} ends in 60 days — renew or close out deliberately"))
    # insurance renewals: cover never lapses silently — 30 days out
    for policy in anchors.get("insurance policies", []):
        renewal = date.fromisoformat(policy["renewal"]) if isinstance(policy["renewal"], str) else policy["renewal"]
        if (renewal - day).days == 30:
            jobs.append(CadenceJob("insurance-renewal-warning", "date-driven",
                                   f"{policy.get('what', 'policy')} renews in 30 days — the quote work starts now"))
    # expense claims: 14 days after returning, unfiled claims stop being private matters
    for trip in anchors.get("trips", []):
        end = date.fromisoformat(trip["end"]) if isinstance(trip["end"], str) else trip["end"]
        if (day - end).days == 14 and not trip.get("claim filed"):
            jobs.append(CadenceJob("expense-claim-due", "date-driven",
                                   f"the {trip.get('what', 'trip')} claim is at the 14-day line — expenses close or they surface"))
    for board in anchors.get("board meetings", []):
        meeting_day = date.fromisoformat(board["date"]) if isinstance(board["date"], str) else board["date"]
        days_before = (meeting_day - day).days
        if days_before == 14 and board.get("papers missing"):
            jobs.append(CadenceJob("board-paper-critical", "date-driven",
                                   "a fortnight out with papers missing — Critical to the CEO"))
    return jobs
