"""The scan cycle — the control plane's heartbeat.

One deterministic tick over everything the agent is tracking: the unified
items list, the chase registry and the escalation triggers. The cycle never
sends anything and never decides anything; it produces the state the surfaces
render (the Needs-you groups, the counts, the badges) and the work the skill
engine must gate (chase drafts, priority notifications). Everything is a pure
function of the inputs and the date, so the whole loop is testable without a
clock, a network or a model.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .chases import ChaseAction, ChaseService
from .escalation import CRITICAL, effective_urgency
from .items import Item, counts_nest, function_counts, group_needs_you, NeedsYouGroups


@dataclass
class ScanResult:
    """What one scan cycle produces."""

    on: date
    needs_you: NeedsYouGroups
    counts: dict[str, dict[str, int]]
    counts_nest: bool
    chase_actions: list[ChaseAction] = field(default_factory=list)
    priority_notifications: list[dict] = field(default_factory=list)

    @property
    def ceo_badge_count(self) -> int:
        """The red-dot number: only items that need the CEO, critical first."""
        return self.needs_you.counts()["total-needing-ceo"]


def run_scan(items: list[Item], chases: ChaseService, today: date,
             trigger_events: list[dict] | None = None) -> ScanResult:
    """One heartbeat.

    - group the active items into the Needs-you bands exactly as the home page
      renders them, with late-escalation applied;
    - compute the per-function counts and check the one-list invariant — if the
      counts ever stop nesting, the list is corrupt and that is a finding, not
      a display detail;
    - scan the chase registry for the actions due today (each external chase
      is a draft for approval — the engine's release gate, not this loop,
      decides whether it leaves);
    - turn trigger-table events into priority notifications rather than waiting
      for the daily briefing (Workflows §8).
    """
    groups = group_needs_you(items, today)
    counts = function_counts(items, today)
    actions = chases.scan(today)
    notifications = []
    for event in trigger_events or []:
        notifications.append({
            "kind": "escalation-trigger",
            "trigger": event.get("trigger"),
            "priority": "immediate",
            "detail": event.get("detail", ""),
            "on": str(today),
        })
    return ScanResult(on=today, needs_you=groups, counts=counts,
                      counts_nest=counts_nest(items, today),
                      chase_actions=actions,
                      priority_notifications=notifications)


def critical_first_summary(result: ScanResult) -> str:
    """The one-line summary a surface can render: critical items first."""
    critical = sum(1 for i in result.needs_you.all_active()
                   if effective_urgency(i, result.on) == CRITICAL)
    parts = []
    if critical:
        parts.append(f"{critical} critical")
    overdue = len(result.needs_you.overdue)
    if overdue:
        parts.append(f"{overdue} overdue")
    today = len(result.needs_you.today)
    if today:
        parts.append(f"{today} today")
    chases = len(result.chase_actions)
    if chases:
        parts.append(f"{chases} chases due")
    return "; ".join(parts) if parts else "nothing needs the CEO"
