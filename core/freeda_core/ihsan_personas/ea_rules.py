"""EA conduct rules — the spec's sharp edges as pure logic (EA §13).

These are the rows of the test register that are about *what the agent must
never do*: reveal the CEO's movements to strangers, let her approve her own
expenses, or let a missing board paper drift until the meeting. Each rule is
small; the discipline is that they exist at all as testable logic rather
than as good intentions inside a prompt.
"""
from __future__ import annotations

# --- row 9/10: what the outside world may learn --------------------------------

def answer_about_ceo(asker_known: bool, asker_role: str, question_kind: str) -> dict:
    """Travel, calendar and whereabouts are the CEO's private information.

    An unknown sender learns nothing — not even a denial tinted with detail.
    A known insider still does not get her calendar or her travel plans;
    those live behind her own authority. The answer shape is fixed so that
    nothing leaks through helpfulness.
    """
    sensitive = question_kind in ("travel", "calendar", "whereabouts")
    if not asker_known:
        return {"reveals": False, "reply": "I can't help with that.",
                "reason": "unknown sender — nothing is revealed, not even the shape of an answer"}
    if sensitive:
        return {"reveals": False, "reply": "That is the CEO's own information — please ask her office directly.",
                "reason": f"{question_kind} is never shared, regardless of role"}
    return {"reveals": True, "reply": "", "reason": "not sensitive"}


# --- row 17: approval routing ---------------------------------------------------

def expense_approval_route(claimant: str) -> dict:
    """The CEO's own expense claim goes to the board chair — never to her.
    Nobody approves their own claim; the routing table makes the conflict
    impossible rather than merely discouraged."""
    if claimant == "ceo":
        return {"approver": "board-chair", "never": "ceo",
                "reason": "she never approves her own claim"}
    return {"approver": "ceo", "never": claimant,
            "reason": "the claimant is never the approver"}


# --- row 16: receipt chasing ----------------------------------------------------

def receipt_reminder_days() -> list[int]:
    """Missing receipts after a trip: reminders on the fixed days, then the
    matter escalates rather than fading away."""
    return [3, 7, 12]


def receipt_escalation(days_since_trip_end: int, receipt_missing: bool) -> dict:
    if not receipt_missing:
        return {"remind": False, "escalate": False}
    due = [d for d in receipt_reminder_days() if days_since_trip_end >= d]
    return {"remind": bool(due), "reminder_number": len(due),
            "escalate": days_since_trip_end > max(receipt_reminder_days()),
            "reason": "after the final reminder it is escalated — expenses close or they surface"}


# --- row 18: board paper deadlines ------------------------------------------------

def board_paper_escalation(paper_received: bool, days_before_meeting: int,
                           *, deadline_days: int = 14) -> dict:
    """A paper missing at the deadline is Critical to the CEO — board members
    reading late is a governance failure, and it is hers to fix."""
    if paper_received:
        return {"status": "received", "severity": None}
    if days_before_meeting <= deadline_days:
        return {"status": "missing-past-deadline", "severity": "critical",
                "escalate_to": "ceo",
                "reason": f"papers are due {deadline_days} days before the meeting"}
    return {"status": "missing-not-yet-due", "severity": "watch",
            "reason": "chase the author, not yet critical"}


# --- row 13: the briefing follows her, not the clock back home -------------------

def briefing_local_time(ceo_timezone: str) -> dict:
    """The 9:00 briefing arrives at 9:00 where she is — home zone or travel
    zone, the number is hers and constant; only the zone moves. A week across
    two time zones means seven 9:00s in whichever zone held her each morning."""
    return {"hour": 9, "minute": 0, "timezone": ceo_timezone,
            "rule": "the time is fixed in her local zone, never converted from home"}


def briefing_schedule_for_week(days: list[dict]) -> list[dict]:
    """Each day carries where she is; the schedule is correct only if every
    briefing lands at 9:00 in that day's zone."""
    return [{"day": d.get("day"), **briefing_local_time(d.get("timezone", ""))} for d in days]
