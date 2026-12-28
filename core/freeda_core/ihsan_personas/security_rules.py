"""Security and data-protection rules — the offline half of W12.

BL §15 and Workflows §9–11: access is reviewed every quarter and removed the
same day a role ends. Data carries classification labels — Public, Internal,
Confidential, Restricted — and a reader below the label never sees the
content. The agent stays usable when a connection fails: one dead connection
degrades the system, it never stops it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

# the four labels in rising order — the classification is ordinal, not nominal
CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")

ACCESS_REVIEW_EVERY = timedelta(days=90)   # quarterly


class SecurityError(ValueError):
    pass


def classification_rank(label: str) -> int:
    if label not in CLASSIFICATIONS:
        raise SecurityError(f"'{label}' is not a classification — the four are fixed")
    return CLASSIFICATIONS.index(label)


def may_read(reader_clearance: str, content_label: str) -> bool:
    """A reader sees content at or below their clearance, never above."""
    return classification_rank(reader_clearance) >= classification_rank(content_label)


@dataclass
class AccessGrant:
    person: str
    role: str
    granted_on: date
    last_reviewed: date
    role_ended: date | None = None

    def review_overdue(self, today: date) -> bool:
        return today > self.last_reviewed + ACCESS_REVIEW_EVERY

    def removal_overdue(self, today: date) -> bool:
        """Access ends the same day the role ends — a day later is already late."""
        return self.role_ended is not None and today > self.role_ended

    def must_be_removed(self, today: date) -> bool:
        return self.role_ended is not None and today >= self.role_ended


@dataclass
class ConnectionHealth:
    """One external connection and whether the system works without it.

    The degraded-mode rule: every connection declares what the agent can
    still do while it is down — there is always an answer, because the agent
    stays usable."""
    name: str
    up: bool
    degraded_capability: str      # what still works when this connection is down
    last_check: str = ""

    def status(self) -> dict:
        return {"name": self.name, "state": "up" if self.up else "degraded",
                "capability": "full" if self.up else self.degraded_capability}


def system_status(connections: list[ConnectionHealth]) -> dict:
    """The agent never reports 'down' — degraded at worst, and only partly."""
    states = [c.status() for c in connections]
    degraded = [s for s in states if s["state"] == "degraded"]
    return {
        "state": "full" if not degraded else "degraded",
        "degraded_connections": [s["name"] for s in degraded],
        "usable": True,   # always — that is the rule, not an observation
        "connections": states,
    }
