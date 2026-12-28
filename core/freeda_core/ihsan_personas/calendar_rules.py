"""The calendar rules engine — W7.3.

Build List §11/§16 and EA rules: working weeks and holidays in Kenya,
Somalia, the Gulf and the US, including Ramadan and Eid; no meetings on
travel days, during prayer times, family time or at night; protected time is
never offered; booking rules (maximum meetings per day, minimum gap) are
hers to set in Settings — nothing here is a constant the code owns.

Every rule is configuration. The engine only knows how to apply them: a slot
is valid or it is not, and the reason names the rule that excludes it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

# the default working weeks as data — editable in Settings, never hardcoded logic
DEFAULT_WORKING_WEEKS = {
    "kenya": (0, 1, 2, 3, 4),           # Monday–Friday
    "us": (0, 1, 2, 3, 4),
    "somalia": (5, 6, 0, 1, 2, 3),      # Saturday–Thursday; Friday is the holy day
    "gulf": (6, 0, 1, 2, 3),            # Sunday–Thursday
}

NIGHT_START = time(20, 0)     # after this: night, no meetings — hers to change
NIGHT_END = time(7, 0)        # before this: night


@dataclass
class CalendarRules:
    """Her rules, all of it configuration. The engine owns none of it."""
    working_weeks: dict = field(default_factory=lambda: dict(DEFAULT_WORKING_WEEKS))
    home_country: str = "kenya"
    holidays: set = field(default_factory=set)          # dates incl. Ramadan and Eid
    travel_days: set = field(default_factory=set)
    prayer_times: list = field(default_factory=list)    # (start, end) time pairs per day
    family_time: tuple | None = None                    # (start, end) daily
    protected_blocks: dict = field(default_factory=dict)  # date -> [(start, end), ...]
    max_meetings_per_day: int = 6
    min_gap_minutes: int = 15
    night_start: time = NIGHT_START
    night_end: time = NIGHT_END


def _overlaps(a_start: time, a_end: time, b_start: time, b_end: time) -> bool:
    return a_start < b_end and b_start < a_end


def slot_violations(day: date, start: time, end: time, rules: CalendarRules,
                    existing: list | None = None, *, country: str | None = None) -> list[str]:
    """Every rule a slot breaks, each named. Empty list = valid."""
    violations: list[str] = []
    working = rules.working_weeks.get(country or rules.home_country, ())
    if day.weekday() not in working:
        violations.append(f"not a working day in {country or rules.home_country}")
    if day in rules.holidays:
        violations.append("a holiday — including Ramadan and Eid — is never offered")
    if day in rules.travel_days:
        violations.append("no meetings on travel days")
    if start >= rules.night_start or end <= rules.night_end or (end > start and end > rules.night_start):
        violations.append("no meetings at night")
    for p_start, p_end in rules.prayer_times:
        if _overlaps(start, end, p_start, p_end):
            violations.append("no meetings during prayer times")
            break
    if rules.family_time and _overlaps(start, end, *rules.family_time):
        violations.append("no meetings in family time")
    for b_start, b_end in rules.protected_blocks.get(day, []):
        if _overlaps(start, end, b_start, b_end):
            violations.append("protected time is never offered")
            break
    if existing is not None:
        same_day = [m for m in existing if m.get("day") == day]
        if len(same_day) >= rules.max_meetings_per_day:
            violations.append(f"at most {rules.max_meetings_per_day} meetings in a day — her rule")
        gap = timedelta(minutes=rules.min_gap_minutes)
        slot_start = datetime.combine(day, start)
        slot_end = datetime.combine(day, end)
        for meeting in same_day:
            m_start = datetime.combine(day, meeting.get("start", time(0, 0)))
            m_end = datetime.combine(day, meeting.get("end", time(0, 0)))
            if slot_start < m_end + gap and m_start < slot_end + gap and not _overlaps(start, end, meeting.get("start"), meeting.get("end")):
                if slot_start < m_end + gap and slot_end + gap > m_start:
                    violations.append(f"less than {rules.min_gap_minutes} minutes between meetings — her rule")
                    break
            if _overlaps(start, end, meeting.get("start"), meeting.get("end")):
                violations.append("clashes with an existing meeting")
                break
    return violations


def find_slots(day: date, duration_minutes: int, rules: CalendarRules,
               existing: list | None = None, *, country: str | None = None,
               earliest: time = time(8, 0), latest: time = time(18, 0),
               wanted: int = 3) -> list[tuple[time, time]]:
    """2 or 3 times that follow her rules — what the agent offers, never more."""
    found: list[tuple[time, time]] = []
    step = timedelta(minutes=30)
    cursor = datetime.combine(day, earliest)
    last = datetime.combine(day, latest)
    while cursor + timedelta(minutes=duration_minutes) <= last and len(found) < wanted:
        start = cursor.time()
        end = (cursor + timedelta(minutes=duration_minutes)).time()
        if not slot_violations(day, start, end, rules, existing, country=country):
            found.append((start, end))
        cursor += step
    return found


def shared_working_days(country_a: str, country_b: str, rules: CalendarRules) -> tuple:
    """The days both sides work — a meeting is proposed only on one of these.
    A Gulf partner on a Friday: the intersection decides, not enthusiasm."""
    a = set(rules.working_weeks.get(country_a, ()))
    b = set(rules.working_weeks.get(country_b, ()))
    return tuple(sorted(a & b))
