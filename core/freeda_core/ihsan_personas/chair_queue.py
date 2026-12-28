"""The board chair's queue — the CEO never approves her own.

Workflows §5 / Build List §15: the CEO's trip requests, expense claims and
cash advances route to the board chair. What lands in the chair's For-you
is not a raw ask but a checked one: the verification ticks are computed
before the chair ever sees the card — within the travel policy, within the
budget line, no clash with board or committee meetings, the security check
answered. The chair sees only the documents attached to the request,
nothing else from the CEO's workspace.

The chair's actions carry the same 15-second undo as the CEO's own, and
every action is logged back to the CEO the same day — the chair's power
over her requests is never invisible to her.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

UNDO_SECONDS = 15


class ChairQueueError(ValueError):
    pass


@dataclass
class TripRequest:
    request_id: str
    destination: str
    purpose: str
    dates: str
    paid_by: str
    estimate: str
    cash_advance: str = "None"
    attachments: list = field(default_factory=list)     # the only documents the chair sees
    # the checks, computed before the card exists — a check nobody ran is False
    within_travel_policy: bool = False
    within_budget_line: bool = False
    no_clash_with_meetings: bool = False
    security_check: str = "not needed"                  # or the outcome, verbatim


@dataclass
class ChairAction:
    request_id: str
    action: str                           # approve | edit | reject
    at: datetime
    what_the_chair_saw: str               # the record is what you saw and when
    undone: bool = False


@dataclass
class ChairQueueItem:
    request: TripRequest
    checks: list                          # the verification ticks, verbatim lines
    submitted: date

    def for_you_line(self) -> dict:
        r = self.request
        return {"title": f"CEO trip request, {r.destination}",
                "subtitle": "Purpose, dates, estimate and the invitation attached; "
                            "checked against the travel policy",
                "action": "approve", "kind": "trip-request"}


class ChairQueue:
    def __init__(self) -> None:
        self.items: list[ChairQueueItem] = []
        self.actions: list[ChairAction] = []
        self.ceo_log: list[dict] = []

    def submit(self, request: TripRequest, on: date) -> ChairQueueItem:
        """A CEO trip request lands in the chair's For-you — checked first.
        The requester is structurally absent: there is no path by which the
        CEO approves this."""
        checks = []
        if request.within_travel_policy:
            checks.append("Within the travel and expense policy")
        if request.within_budget_line:
            checks.append("Within the budget line")
        if request.no_clash_with_meetings:
            checks.append("No clash with board or committee meetings")
        checks.append(f"Security check for the destination: {request.security_check}")
        item = ChairQueueItem(request=request, checks=checks, submitted=on)
        self.items.append(item)
        return item

    def act(self, request_id: str, action: str, at: datetime, what_seen: str) -> ChairAction:
        if action not in ("approve", "edit", "reject"):
            raise ChairQueueError(f"'{action}' is not a chair action — approve, edit or reject")
        if not any(i.request.request_id == request_id for i in self.items):
            raise ChairQueueError(f"no request {request_id} in the chair's queue")
        record = ChairAction(request_id=request_id, action=action, at=at, what_the_chair_saw=what_seen)
        self.actions.append(record)
        # reported to the CEO the same day — the log line is written now, dated now
        self.ceo_log.append({"request_id": request_id, "action": action, "at": at.isoformat(),
                             "reported": at.date().isoformat()})
        return record

    def undo(self, record: ChairAction, at: datetime) -> None:
        """The 15 seconds are the same 15 seconds the CEO gets — no longer
        for the chair than for her."""
        if record.undone:
            raise ChairQueueError("already undone")
        if at - record.at > timedelta(seconds=UNDO_SECONDS):
            raise ChairQueueError("the 15 seconds have passed — the action stands")
        record.undone = True
        self.ceo_log.append({"request_id": record.request_id, "action": f"{record.action} undone",
                             "at": at.isoformat(), "reported": at.date().isoformat()})

    def ceo_report(self, on: date) -> list[dict]:
        """Same-day means same-day: the report holds only what happened today,
        and it never holds nothing if something happened."""
        return [line for line in self.ceo_log if line["reported"] == on.isoformat()]


def demo_queue() -> ChairQueue:
    """The spec's example: the [City 2] February trip, due in the chair's
    queue by January 6."""
    queue = ChairQueue()
    queue.submit(TripRequest(
        request_id="trip-city2-feb",
        destination="[City 2], February",
        purpose="Meeting with [partner] on the [fisheries joint venture]",
        dates="February [date] to [date], 3 nights",
        paid_by="Ladhan · travel budget line",
        estimate="Flights, hotel, daily allowance, ground transport: [USD X]",
        attachments=["The invitation", "Draft itinerary"],
        within_travel_policy=True, within_budget_line=True, no_clash_with_meetings=True,
    ), on=date(2026, 12, 28))
    return queue
