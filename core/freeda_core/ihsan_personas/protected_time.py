"""Protected time — the rules the agent follows when it books the CEO's time.

Verbatim from the EA design's Protected time and rules page. These are
never offered to anyone and never overwritten. The spec defaults are pinned
here so the settings page can be checked against them: no meetings before
9:00, focus time weekdays 10:00 to 11:30, prayers 15 minutes from the start
of each, family 18:30-20:00 (Fridays 17:00-20:00), night 22:00-06:00,
evenings 20:00-22:00 are working time with no meetings unless she asks.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time

NO_MEETINGS_BEFORE = time(9, 0)
FOCUS_START = time(10, 0)
FOCUS_END = time(11, 30)
FAMILY_START = time(18, 30)
FAMILY_END = time(20, 0)
FRIDAY_FAMILY_START = time(17, 0)
NIGHT_START = time(22, 0)
NIGHT_END = time(6, 0)
EVENING_START = time(20, 0)
EVENING_END = time(22, 0)
PRAYER_BUFFER_MINUTES = 15
PRAYERS = ("Dhuhr", "Asr", "Maghrib")

# booking rules, verbatim: the defaults the agent holds until she changes them
BOOKING_RULES = {
    "external requests": "tentative until you agree",
    "unknown senders": "holding reply, never accepted",
    "travel days": "no meetings",
    "meetings you ask for": "you approve every one, until you change this",
    "no reply": "follow-up after 2 working days, once you approve it",
    "who sees your calendar": "others see Busy; sensitive meetings private",
    "sent from": "ihsan@ihsanfund.org, Office of the CEO",
}


def _in(t: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= t < end
    return t >= start or t < end          # overnight windows


def protected_reason(moment: datetime, *, prayer_times: list[time] | None = None) -> str | None:
    """Why a meeting may not be booked at this moment, or None if it may.
    Prayer times come from where she is — pass the day's three starts."""
    t = moment.time()
    if t < NO_MEETINGS_BEFORE:
        return "no meetings before 9:00"
    if moment.weekday() < 5 and _in(t, FOCUS_START, FOCUS_END):
        return "focus time, weekdays 10:00 to 11:30"
    family_start = FRIDAY_FAMILY_START if moment.weekday() == 4 else FAMILY_START
    if _in(t, family_start, FAMILY_END):
        return "family time"
    if _in(t, NIGHT_START, NIGHT_END):
        return "night quiet hours"
    if _in(t, EVENING_START, EVENING_END):
        return "evening working time — no meetings unless she asks"
    for start in prayer_times or []:
        from datetime import timedelta
        start_dt = datetime.combine(moment.date(), start)
        end_dt = start_dt + timedelta(minutes=PRAYER_BUFFER_MINUTES)
        if start_dt <= moment < end_dt:
            return "prayer buffer — 15 minutes from the start"
    return None


@dataclass
class RuleCheck:
    """The control-panel proof: the settings page must equal these pins."""

    def verify_settings(self, settings: dict) -> list[str]:
        violations = []
        if settings.get("no_meetings_before") != "09:00":
            violations.append("no meetings before 9:00 is a spec default, not a preference")
        if settings.get("focus_time") != "10:00-11:30":
            violations.append("focus time 10:00-11:30 weekdays is a spec default")
        return violations
