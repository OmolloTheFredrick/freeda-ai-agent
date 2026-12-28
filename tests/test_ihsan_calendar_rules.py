"""W7.3: the calendar rules engine — every rule configuration, violations named."""
from datetime import date, time

from freeda_core.ihsan_personas.calendar_rules import (
    CalendarRules, find_slots, slot_violations,
)

MONDAY = date(2026, 1, 5)
FRIDAY = date(2026, 1, 9)
SATURDAY = date(2026, 1, 10)


def test_friday_is_not_working_in_somalia_but_is_in_kenya():
    rules = CalendarRules()
    assert slot_violations(FRIDAY, time(10), time(11), rules, country="somalia") != []
    assert slot_violations(FRIDAY, time(10), time(11), rules, country="kenya") == []


def test_saturday_is_working_in_somalia_not_in_kenya():
    rules = CalendarRules()
    assert slot_violations(SATURDAY, time(10), time(11), rules, country="somalia") == []
    assert slot_violations(SATURDAY, time(10), time(11), rules, country="kenya") != []


def test_holidays_including_ramadan_and_eid_are_never_offered():
    eid = date(2026, 3, 20)
    rules = CalendarRules(holidays={eid})
    violations = slot_violations(eid, time(10), time(11), rules)
    assert any("holiday" in v for v in violations)


def test_travel_days_prayer_times_family_time_nights():
    rules = CalendarRules(
        travel_days={MONDAY},
        prayer_times=[(time(12, 30), time(13, 0))],
        family_time=(time(17, 0), time(19, 0)))
    assert any("travel" in v for v in slot_violations(MONDAY, time(10), time(11), rules))
    tuesday = date(2026, 1, 6)
    assert any("prayer" in v for v in slot_violations(tuesday, time(12, 15), time(12, 45), rules))
    assert any("family" in v for v in slot_violations(tuesday, time(17, 30), time(18, 0), rules))
    assert any("night" in v for v in slot_violations(tuesday, time(21, 0), time(21, 30), rules))


def test_protected_time_is_never_offered():
    rules = CalendarRules(protected_blocks={MONDAY: [(time(9, 0), time(11, 0))]})
    violations = slot_violations(MONDAY, time(9, 30), time(10, 30), rules)
    assert any("protected" in v for v in violations)
    # adjacent is fine
    assert slot_violations(MONDAY, time(11, 30), time(12, 0), rules) == []


def test_max_meetings_and_gap_are_hers_to_set():
    rules = CalendarRules(max_meetings_per_day=1, min_gap_minutes=30)
    existing = [{"day": MONDAY, "start": time(10, 0), "end": time(11, 0)}]
    violations = slot_violations(MONDAY, time(14, 0), time(15, 0), rules, existing)
    assert any("at most 1 meetings" in v for v in violations)
    rules2 = CalendarRules(max_meetings_per_day=6, min_gap_minutes=30)
    close = slot_violations(MONDAY, time(11, 15), time(12, 0), rules2, existing)
    assert any("minutes between" in v for v in close)


def test_clashes_detected():
    existing = [{"day": MONDAY, "start": time(10, 0), "end": time(11, 0)}]
    violations = slot_violations(MONDAY, time(10, 30), time(11, 30), CalendarRules(), existing)
    assert any("clashes" in v for v in violations)


def test_find_slots_offers_at_most_three_rule_following_times():
    rules = CalendarRules(protected_blocks={MONDAY: [(time(9, 0), time(12, 0))]})
    slots = find_slots(MONDAY, 60, rules)
    assert 1 <= len(slots) <= 3
    for start, end in slots:
        assert slot_violations(MONDAY, start, end, rules) == []
        assert not (start < time(12, 0) and end > time(9, 0))  # nothing inside protected time


def test_the_rules_are_configuration_not_constants():
    # she can change her working week, the gap, the cap — the engine just applies them
    rules = CalendarRules(max_meetings_per_day=2, min_gap_minutes=45)
    assert rules.max_meetings_per_day == 2
    rules.working_weeks["kenya"] = (0, 1, 2, 3)
    assert slot_violations(FRIDAY, time(10), time(11), rules, country="kenya") != []
