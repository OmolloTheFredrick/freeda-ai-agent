"""The settings machinery — W13.

Build List §16: everything the CEO can change without code, seven sections.
Each setting shows what it does, its current value, who can change it. The
permission model is exact: the CEO alone for her own settings; the CEO and
Adeso IT together for important ones. Settings the board decides are entered
by those two — the board cannot change anything in the system directly, and
nobody else can change any setting at all. Every change is recorded in the
Activity log with before and after.

No repeats: focus time, booking rules and away dates live on Calendar;
portal access and security live on the Board portal page. Settings links to
them — they are never editable here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SECTIONS = ("Your day", "Notifications and quiet hours", "Approvals and safety",
            "Timings and reminders", "Board portal", "People and access", "The agent")

# the two permission classes — there is no third
CEO_ALONE = "ceo-alone"
CEO_AND_ADESO_IT = "ceo-and-adeso-it"

# settings that live elsewhere — the no-repeats rule, enforced structurally
LIVES_ELSEWHERE = frozenset({"focus-time", "booking-rules", "away-dates",
                             "portal-access", "portal-security"})


class SettingsError(ValueError):
    pass


@dataclass
class Setting:
    key: str
    section: str
    what_it_does: str
    value: object
    permission: str
    locked: bool = False          # e.g. Ask-me-first locked until the matrix is approved
    lock_reason: str = ""

    def validate(self) -> None:
        if self.section not in SECTIONS:
            raise SettingsError(f"'{self.section}' is not one of the seven sections")
        if self.permission not in (CEO_ALONE, CEO_AND_ADESO_IT):
            raise SettingsError("a setting is changed by the CEO alone, or by the CEO and Adeso IT together")
        if self.key in LIVES_ELSEWHERE:
            raise SettingsError(f"'{self.key}' lives on its own page — Settings links to it, never repeats it")


@dataclass
class SettingsStore:
    settings: dict = field(default_factory=dict)
    change_log: list = field(default_factory=list)

    def add(self, setting: Setting) -> None:
        setting.validate()
        self.settings[setting.key] = setting

    def change(self, key: str, new_value, *, by_ceo: bool, by_adeso_it: bool) -> dict:
        """Apply a change through the permission model. Returns the log line —
        every change lands in the Activity log with before and after."""
        if key not in self.settings:
            raise SettingsError(f"no setting '{key}'")
        setting = self.settings[key]
        if setting.locked:
            raise SettingsError(f"locked: {setting.lock_reason}")
        if setting.permission == CEO_ALONE and not by_ceo:
            raise SettingsError("the CEO alone changes this setting")
        if setting.permission == CEO_AND_ADESO_IT and not (by_ceo and by_adeso_it):
            raise SettingsError("this setting needs the CEO and Adeso IT together")
        before = setting.value
        setting.value = new_value
        line = {"setting": key, "before": before, "after": new_value,
                "kind": "Changed", "by": "ceo+adeso-it" if by_adeso_it else "ceo"}
        self.change_log.append(line)
        return line


def current_values() -> list[Setting]:
    """The BL §16 table as controlled data — the current values the spec fixes."""
    return [
        Setting("daily-briefing", "Your day", "when the morning briefing is ready",
                "9:00 a.m., where the CEO is", CEO_ALONE),
        Setting("time-zone", "Your day", "the time zone everything shows in",
                "follows her phone; asks before switching", CEO_ALONE),
        Setting("quiet-hours", "Notifications and quiet hours",
                "when the phone is quiet", 
                "night 10 p.m. to 6 a.m.; family time 6:30 to 8 p.m., Fridays 5 to 8 p.m.",
                CEO_ALONE),
        Setting("ask-me-first", "Approvals and safety", "what needs her approval before it goes out",
                "everything that goes to another person", CEO_AND_ADESO_IT,
                locked=True, lock_reason="locked until the authorisation matrix is approved"),
        Setting("undo-window", "Approvals and safety", "seconds to undo after approving",
                15, CEO_ALONE),
        Setting("late-items-move-up", "Timings and reminders", "how urgency escalates",
                "Important past due becomes Critical; Routine past due becomes Important",
                CEO_AND_ADESO_IT),
        Setting("follow-up-chase", "Timings and reminders", "the universal chase timing",
                "after 2 working days, again after 2 more, then to the CEO", CEO_AND_ADESO_IT),
        Setting("meeting-requests", "Approvals and safety", "who approves meeting requests",
                "the CEO approves every one", CEO_ALONE),
    ]
