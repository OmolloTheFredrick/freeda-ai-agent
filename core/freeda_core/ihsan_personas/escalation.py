"""Escalation, chasing and urgency rules for the Ihsan control plane.

Encodes the client specification (Workflows §7/§8, Build List §4/§16):

- every chaser fires after 2 working days, again after 2 more, then goes to
  the CEO; weekends and holidays never count; the same rule applies to every
  chaser in the system, and each chaser is approved by the CEO before it sends;
- Important items past their due date become Critical; Routine items past their
  deadline become Important; nothing ever leaves Critical except by the CEO;
- the escalation triggers in Workflows §8 produce an immediate priority
  notification rather than waiting for the daily briefing.

Everything here is deterministic and date-driven so it can be tested without a
live clock. Holiday calendars are configuration, not constants.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable

ROUTINE = "routine"
IMPORTANT = "important"
CRITICAL = "critical"

# Working-day chase intervals (Workflows §5/§7): chase at +2, again at +4,
# then the CEO is told at +6 — counted in working days only.
CHASE_STEP_DAYS = (2, 2, 2)


def is_working_day(day: date, holidays: Iterable[date] = ()) -> bool:
    """Weekends never count; holidays are configuration passed in by the caller."""
    if day.weekday() >= 5:
        return False
    return day not in set(holidays)


def add_working_days(start: date, count: int, holidays: Iterable[date] = ()) -> date:
    """The date ``count`` working days after ``start`` (start itself never counts)."""
    holidays = set(holidays)
    current = start
    remaining = count
    while remaining > 0:
        current += timedelta(days=1)
        if is_working_day(current, holidays):
            remaining -= 1
    return current


@dataclass(frozen=True)
class ChaseSchedule:
    """When a chaser sequence fires for something sent on ``sent_on``."""

    sent_on: date
    first_chase: date
    second_chase: date
    escalate_to_ceo: date


def chase_schedule(sent_on: date, holidays: Iterable[date] = ()) -> ChaseSchedule:
    """The universal 2+2+2-working-day chase rule. No chaser uses any other timing."""
    first = add_working_days(sent_on, CHASE_STEP_DAYS[0], holidays)
    second = add_working_days(first, CHASE_STEP_DAYS[1], holidays)
    escalate = add_working_days(second, CHASE_STEP_DAYS[2], holidays)
    return ChaseSchedule(sent_on=sent_on, first_chase=first,
                         second_chase=second, escalate_to_ceo=escalate)


@dataclass
class ChaseState:
    """Tracks one outbound item through its chase sequence."""

    sent_on: date
    schedule: ChaseSchedule
    chases_sent: int = 0
    escalated: bool = False

    def due_action(self, today: date) -> str | None:
        """The chase action due on ``today``, or None. Every action is a draft:
        the CEO approves each chaser before it is sent (Build List §16)."""
        if self.escalated:
            return None
        if self.chases_sent == 0 and today >= self.schedule.first_chase:
            return "draft-first-chase"
        if self.chases_sent == 1 and today >= self.schedule.second_chase:
            return "draft-second-chase"
        if self.chases_sent >= 2 and today >= self.schedule.escalate_to_ceo:
            return "tell-the-ceo"
        return None

    def record_chase_sent(self) -> None:
        self.chases_sent += 1

    def record_escalated(self) -> None:
        self.escalated = True


@dataclass
class WorkItem:
    """An item in the unified list behind every page."""

    item_id: str
    urgency: str
    due: date | None = None
    demoted_from_critical_by_ceo: bool = False


def effective_urgency(item: WorkItem, today: date) -> str:
    """Late items move up, never down (Build List §4/§16).

    Important past due becomes Critical; Routine past due becomes Important.
    The agent never moves anything out of Critical — only the CEO can, and her
    demotion is recorded on the item, not inferred here.
    """
    if item.urgency == CRITICAL:
        return CRITICAL
    if item.due is not None and today > item.due:
        if item.urgency == IMPORTANT:
            return CRITICAL
        if item.urgency == ROUTINE:
            return IMPORTANT
    return item.urgency


def demote_critical(item: WorkItem, *, by: str) -> None:
    """Only the CEO can move an item out of Critical (Build List §4/§16)."""
    if item.urgency != CRITICAL:
        raise ValueError("only Critical items can be demoted")
    if by != "ceo":
        raise ValueError("only the CEO can move an item out of Critical")
    item.urgency = IMPORTANT
    item.demoted_from_critical_by_ceo = True


# The immediate-escalation triggers (Workflows §8). These produce a priority
# notification at once, not a line in the next daily briefing. Each trigger is a
# fact pattern the detecting skill supplies; this table exists so no trigger can
# be silently dropped and so tests can pin the complete list.
IMMEDIATE_ESCALATION_TRIGGERS = (
    "compliance-or-contract-deadline-within-7-days-off-track",
    "budget-over-10-percent",
    "milestone-over-2-weeks-late",
    "missed-payroll-or-supplier-payment",
    "legal-threat-claim-regulator-letter-or-media-enquiry",
    "payment-or-bank-details-or-signatory-change-request",
    "urgent-confidential-information-request",
    "due-diligence-red-flag",
    "sanctions-or-pep-match",
    "suspected-fraud",
    "conflict-of-interest",
    "land-title-dispute",
    "licence-problems",
    "security-incident",
    "somali-political-exposure",
    "sharia-concern",
    "possible-data-breach",
    "unusual-login-or-access-request",
    "workflow-cannot-complete",
    "conflicting-sources-on-something-material",
    "board-or-committee-checklist-escalation",
)


@dataclass
class EscalationEvent:
    trigger: str
    detail: str
    at: datetime
    delivered_as: str = field(default="priority-notification")

    def __post_init__(self) -> None:
        if self.trigger not in IMMEDIATE_ESCALATION_TRIGGERS:
            raise ValueError(f"unknown escalation trigger: {self.trigger}")
        if self.delivered_as != "priority-notification":
            raise ValueError("escalations are priority notifications, never briefing lines")
