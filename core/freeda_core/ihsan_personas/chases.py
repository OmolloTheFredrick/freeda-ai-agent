"""The chase service — the runtime loop over everything awaiting a reply.

Workflows §5/§7: whenever Ihsan asks someone for something and hears nothing,
the universal 2+2+2-working-day sequence fires. Each chaser is a draft the CEO
approves before it is sent — the service never sends anything itself; it
produces chase actions for the skill engine, where they pass through the same
release gate as every other external action. A reply (or the awaited event
happening) cancels the sequence; everything is recorded for audit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

from .escalation import ChaseState, chase_schedule


@dataclass
class AwaitingReply:
    """One outbound request that has not been answered yet."""

    request_id: str
    item_id: str  # the unified-list item this request belongs to
    recipient: str
    subject: str
    sent_on: date
    state: ChaseState
    open: bool = True


@dataclass
class ChaseAction:
    """What the service asks the engine to do for one request on one day."""

    request_id: str
    item_id: str
    kind: str  # draft-first-chase | draft-second-chase | tell-the-ceo
    recipient: str
    subject: str

    @property
    def is_external_draft(self) -> bool:
        """Chases to the recipient leave the organisation: they are drafts for
        CEO approval, never direct sends. Telling the CEO stays internal."""
        return self.kind != "tell-the-ceo"


class ChaseService:
    """The registry of everything awaiting a reply."""

    def __init__(self, holidays: Iterable[date] = ()) -> None:
        self.holidays = tuple(holidays)
        self._awaiting: dict[str, AwaitingReply] = {}
        self.audit: list[dict] = []

    def track(self, request_id: str, *, item_id: str, recipient: str,
              subject: str, sent_on: date) -> AwaitingReply:
        """Start chasing a request from the day it was sent."""
        state = ChaseState(sent_on=sent_on,
                           schedule=chase_schedule(sent_on, self.holidays))
        entry = AwaitingReply(request_id=request_id, item_id=item_id,
                              recipient=recipient, subject=subject,
                              sent_on=sent_on, state=state)
        self._awaiting[request_id] = entry
        self.audit.append({"event": "track", "request_id": request_id, "on": str(sent_on)})
        return entry

    def answer_received(self, request_id: str, *, on: date) -> None:
        """A reply — or the awaited event itself — ends the sequence for good."""
        entry = self._awaiting[request_id]
        entry.open = False
        self.audit.append({"event": "answered", "request_id": request_id, "on": str(on)})

    def scan(self, today: date) -> list[ChaseAction]:
        """Every chase action due today, in tracking order.

        An action is produced once per step: recording it is part of scanning,
        because the draft's existence is the fact that matters for the audit.
        Whether the CEO approves the draft is the engine's business, not this
        service's — a refused draft does not reset the clock.
        """
        actions: list[ChaseAction] = []
        for entry in self._awaiting.values():
            if not entry.open:
                continue
            kind = entry.state.due_action(today)
            if kind is None:
                continue
            actions.append(ChaseAction(request_id=entry.request_id,
                                       item_id=entry.item_id, kind=kind,
                                       recipient=entry.recipient,
                                       subject=entry.subject))
            if kind == "tell-the-ceo":
                entry.state.record_escalated()
            else:
                entry.state.record_chase_sent()
            self.audit.append({"event": kind, "request_id": entry.request_id,
                               "on": str(today)})
        return actions
