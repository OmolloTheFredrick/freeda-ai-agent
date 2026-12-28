"""The unified item model — one list behind every page.

Build List §4/§5: an item dealt with anywhere disappears everywhere; the home
page counts always match the function pages because they are the same list.
Every item carries its function colour, its type label, one of the five status
words, its persona metadata and its dates. Urgency grouping and late-escalation
come from escalation.py; this module adds validation, the Needs-you grouping
with its exact folding behaviour, the Remind-me-later semantics and the nested
counting rule.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .escalation import CRITICAL, IMPORTANT, ROUTINE, effective_urgency

# Build List §4: exactly five progress statuses on every page. Outcome labels
# render green like Done but are outcomes, not progress statuses.
PROGRESS_STATUSES = frozenset({"not-started", "in-progress", "waiting-on", "done", "late"})
OUTCOME_LABELS = frozenset({"approved", "paid", "booked", "signed", "filed", "published"})
FORBIDDEN_STATUS_WORDS = frozenset({
    "drafting", "in-review", "requested", "to-confirm", "to-do", "pending", "not-chosen",
})

# Build List §4: type labels — red only for alerts, purple for messages.
TYPE_LABELS = frozenset({"alert", "decision", "approval", "deadline", "message"})

FUNCTIONS = frozenset({"investments", "governance", "my-office"})


@dataclass
class Item:
    """One row in the unified list."""

    item_id: str
    function: str
    type_label: str
    title: str
    status: str = "not-started"
    urgency: str = ROUTINE
    due: date | None = None
    lead: str | None = None
    consulted: list[str] = field(default_factory=list)
    involved: list[str] = field(default_factory=list)
    approver: str | None = None
    needs_ceo: bool = False
    # the design's second and third lines: one line of explanation in plain
    # words, and where the item comes from ("Email · Drafts to approve")
    explanation: str = ""
    source: str = "" 
    # the artifact itself: what the reviewer reads in full before approving.
    # Empty for items that carry no draft (deadlines, alerts) — their full
    # view is their detail, and the review page says so rather than inventing one.
    draft_text: str = ""
    # the artifacts alongside the draft — the vetting evidence, the invoice,
    # the mandate. Labels only in the demo: their existence is the fact the
    # review depends on. (label, pages) like the resolution kernel carries.
    attachments: list = field(default_factory=list)
    # Remind-me-later state: while snoozed the item is not counted, but a due
    # date always brings it back first (Build List §5).
    snoozed_until: date | None = None
    outcome: str | None = None
    done: bool = False

    def __post_init__(self) -> None:
        if self.function not in FUNCTIONS:
            raise ValueError(f"unknown function {self.function}")
        if self.type_label not in TYPE_LABELS:
            raise ValueError(f"unknown type label {self.type_label}")
        normalised = self.status.replace(" ", "-").lower()
        if normalised in FORBIDDEN_STATUS_WORDS:
            raise ValueError(f"'{self.status}' is not one of the five status words")
        if normalised.startswith("waiting-on"):
            normalised = "waiting-on"
        if normalised not in PROGRESS_STATUSES:
            raise ValueError(f"'{self.status}' is not one of the five status words")
        self.status = normalised
        if self.outcome is not None and self.outcome not in OUTCOME_LABELS:
            raise ValueError(f"unknown outcome label {self.outcome}")

    def visible_urgency(self, today: date) -> str:
        """Effective urgency including late escalation; snoozing never hides a due date."""
        return effective_urgency(self, today)

    def is_snoozed(self, today: date) -> bool:
        if self.snoozed_until is None:
            return False
        # A due date always brings it back first: the return date is the
        # earlier of the snooze expiry and the due date.
        returns = self.snoozed_until
        if self.due is not None and self.due < returns:
            returns = self.due
        return today < returns

    def counts_today(self, today: date) -> bool:
        """Snoozed items are not counted until they come back."""
        return not self.done and not self.is_snoozed(today)


@dataclass
class NeedsYouGroups:
    """The Needs-you list exactly as the home page renders it."""

    overdue: list[Item] = field(default_factory=list)
    today: list[Item] = field(default_factory=list)
    this_week: list[Item] = field(default_factory=list)
    later: list[Item] = field(default_factory=list)
    remind_me_later: list[Item] = field(default_factory=list)
    this_week_folded: bool = False

    def counts(self) -> dict[str, int]:
        return {
            "overdue": len(self.overdue),
            "today": len(self.today),
            "this-week": len(self.this_week),
            "later": len(self.later),
            # snoozed items are never counted until they come back
            "total-needing-ceo": sum(1 for i in self.all_active() if i.needs_ceo),
        }

    def all_active(self) -> list[Item]:
        return self.overdue + self.today + self.this_week + self.later


# This week folds by itself when the list gets long (Build List §5).
THIS_WEEK_FOLD_THRESHOLD = 10


def group_needs_you(items: list[Item], today: date) -> NeedsYouGroups:
    """Group active items most-urgent-first into the home-page bands.

    Overdue: past due. Today: due today, plus anything Critical (Critical means
    now) and urgent board messages. This week: due within 7 days. Later: the
    rest. Snoozed items sit in Remind me later and are not counted.
    """
    groups = NeedsYouGroups()
    active = [i for i in items if not i.done]
    for item in active:
        if item.is_snoozed(today):
            groups.remind_me_later.append(item)
            continue
        # waiting-on items stay in the bands like every other item — the one
        # list holds everything, and the Waiting-on-others panel is a second
        # lens over it, not a separate list (ratified by the day-in-the-life
        # fixture: a waiting-on item can still need her)
        urgency = effective_urgency(item, today)
        overdue = item.due is not None and today > item.due
        if overdue:
            groups.overdue.append(item)
        elif urgency == CRITICAL or (item.due is not None and item.due == today) or (
                item.type_label == "message" and item.needs_ceo):
            groups.today.append(item)
        elif item.due is not None and (item.due - today).days <= 7:
            groups.this_week.append(item)
        elif item.due is None:
            # undated items still surface: critical/important today, routine later
            (groups.today if urgency in (CRITICAL, IMPORTANT) else groups.later).append(item)
        else:
            groups.later.append(item)
    # most urgent first inside every band: critical, important, routine
    order = {CRITICAL: 0, IMPORTANT: 1, ROUTINE: 2}
    for band in (groups.overdue, groups.today, groups.this_week, groups.later):
        band.sort(key=lambda i: (order.get(effective_urgency(i, today), 3),
                                 i.due or date.max))
    groups.this_week_folded = len(groups.this_week) > THIS_WEEK_FOLD_THRESHOLD
    return groups


def function_counts(items: list[Item], today: date) -> dict[str, dict[str, int]]:
    """Per-function counts of items needing the CEO and critical items — what the
    three colour cards show. Counts nest: the function cards sum to the home total."""
    out: dict[str, dict[str, int]] = {}
    for function in sorted(FUNCTIONS):
        mine = [i for i in items
                if i.function == function and i.needs_ceo and i.counts_today(today)]
        out[function] = {
            "needs-ceo": len(mine),
            "critical": sum(1 for i in mine if effective_urgency(i, today) == CRITICAL),
        }
    return out


def counts_nest(items: list[Item], today: date) -> bool:
    """The one-list invariant: function counts sum exactly to the overall count."""
    total = sum(1 for i in items if i.needs_ceo and i.counts_today(today))
    return sum(c["needs-ceo"] for c in function_counts(items, today).values()) == total
