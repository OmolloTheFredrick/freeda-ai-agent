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
    """The full parameter table — every timing rule the spec fixes, as a
    CEO-visible setting. The spec's rule is exact: each rule is written on the
    page it applies to, and is a setting. A rule hard-coded where she cannot
    see it is a rule she does not control."""
    return [
        # ---- Your day ----
        Setting("daily-briefing", "Your day", "when the morning briefing is ready",
                "9:00 a.m., where the CEO is", CEO_ALONE),
        Setting("time-zone", "Your day", "the time zone everything shows in",
                "follows her phone; asks before switching", CEO_ALONE),
        Setting("larger-text", "Your day", "larger type on every page",
                "off", CEO_ALONE),
        Setting("language", "Your day", "interface language",
                "English; Somali and Arabic are built but switched off", CEO_AND_ADESO_IT),

        # ---- Notifications and quiet hours ----
        Setting("quiet-hours", "Notifications and quiet hours", "when the phone is quiet",
                "night 10 p.m. to 6 a.m.; family time 6:30 to 8 p.m., Fridays 5 to 8 p.m.",
                CEO_ALONE),
        Setting("prayer-times", "Notifications and quiet hours", "prayer buffers in the calendar",
                "Dhuhr, Asr and Maghrib, 15 minutes each; Muslim World League times",
                CEO_ALONE),
        Setting("evenings", "Notifications and quiet hours", "the evening window",
                "8 to 10 p.m.: urgent only", CEO_ALONE),
        Setting("phone-alerts", "Notifications and quiet hours", "what reaches the phone",
                "Critical items and board messages; everything else waits for the morning",
                CEO_ALONE),

        # ---- Approvals and safety ----
        Setting("ask-me-first", "Approvals and safety", "what needs her approval before it goes out",
                "everything that goes to another person", CEO_AND_ADESO_IT,
                locked=True, lock_reason="locked until the authorisation matrix is approved"),
        Setting("undo-window", "Approvals and safety", "seconds to undo after approving",
                15, CEO_ALONE),
        Setting("meeting-requests", "Approvals and safety", "who approves meeting requests",
                "the CEO approves every one", CEO_ALONE),
        Setting("morning-batch", "Approvals and safety", "how routine approvals arrive",
                "batched into the morning, not one interruption at a time", CEO_ALONE),
        Setting("critical-escalation", "Approvals and safety", "what may break quiet hours",
                "fraud-shaped mail, legal threats, missed payroll, board urgencies — the list, not a mood",
                CEO_AND_ADESO_IT),
        Setting("backup-approver", "Approvals and safety", "who approves when she is away",
                "the named backup, planned before departure", CEO_AND_ADESO_IT),
        Setting("signing-rules", "Approvals and safety", "who signs",
                "people sign — the agent never signs, files or releases", CEO_AND_ADESO_IT),

        # ---- Timings and reminders ----
        Setting("stalled-deal", "Timings and reminders", "when an untouched deal turns red",
                "14 days without movement", CEO_AND_ADESO_IT),
        Setting("watch-list-trigger", "Timings and reminders", "what puts a deal on the watch list",
                "15% below plan two months running, or under 3 months of cash", CEO_AND_ADESO_IT),
        Setting("portfolio-report-day", "Timings and reminders", "when business reports are due",
                "the 5th working day of the month", CEO_AND_ADESO_IT),
        Setting("document-refresh", "Timings and reminders", "when fundraising documents go stale",
                "older than 6 months: marked Refresh due", CEO_AND_ADESO_IT),
        Setting("follow-up-chase", "Timings and reminders", "the universal chase timing",
                "after 2 working days, again after 2 more, then to the CEO", CEO_AND_ADESO_IT),
        Setting("compliance-alerts", "Timings and reminders", "compliance deadline warnings",
                "60 days, 30 days, 7 days — the last one immediate", CEO_AND_ADESO_IT),
        Setting("contract-expiry-alert", "Timings and reminders", "warning before a contract ends",
                "60 days", CEO_AND_ADESO_IT),
        Setting("insurance-renewal-alert", "Timings and reminders", "warning before cover lapses",
                "30 days", CEO_AND_ADESO_IT),
        Setting("budget-variance", "Timings and reminders", "when a budget variance is explained",
                "over 10% off plan", CEO_AND_ADESO_IT),
        Setting("reforecast-trigger", "Timings and reminders", "when a reforecast is triggered",
                "over 15% off plan", CEO_AND_ADESO_IT),
        Setting("milestone-late", "Timings and reminders", "when a late milestone escalates",
                "2 weeks", CEO_AND_ADESO_IT),
        Setting("vetting-repeat", "Timings and reminders", "when vetting is redone",
                "annually, and on any change of owner or bank details", CEO_AND_ADESO_IT),
        Setting("board-paper-lead", "Timings and reminders", "when board papers are due",
                "complete 14 days before the meeting", CEO_AND_ADESO_IT),
        Setting("expense-claim-window", "Timings and reminders", "when expense claims are due",
                "within 14 days of returning", CEO_AND_ADESO_IT),
        Setting("receipt-chase", "Timings and reminders", "when missing receipts are chased",
                "days 3, 7 and 12 — then escalated, never faded", CEO_AND_ADESO_IT),
        Setting("late-items-move-up", "Timings and reminders", "how urgency escalates",
                "Important past due becomes Critical; Routine past due becomes Important",
                CEO_AND_ADESO_IT),

        # ---- Board portal ----
        Setting("portal-message-retention", "Board portal", "how long portal messages are kept",
                "7 years", CEO_AND_ADESO_IT),
        Setting("comment-privacy-default", "Board portal", "the default audience for a comment",
                "Only me — deleted 30 days after the meeting", CEO_AND_ADESO_IT),
        Setting("portal-offline-reading", "Board portal", "how offline packs behave",
                "inside the app only; cannot print, save or forward; removed after the meeting",
                CEO_AND_ADESO_IT),
        Setting("portal-emails", "Board portal", "what emails members receive",
                "action-only — sign, vote, approve, comment; at most one a day; silence on quiet days",
                CEO_AND_ADESO_IT),
        Setting("portal-help-routing", "Board portal", "where members get help",
                "it@ihsanfund.org for sign-in; ihsan@ihsanfund.org for meetings and papers",
                CEO_AND_ADESO_IT),

        # ---- People and access ----
        Setting("access-review", "People and access", "how often access is reviewed",
                "quarterly", CEO_AND_ADESO_IT),
        Setting("access-revocation", "People and access", "how fast access ends",
                "the same day a member leaves", CEO_AND_ADESO_IT),
        Setting("adeso-cfo-scope", "People and access", "what the Adeso CFO sees",
                "Audit and risk papers and the group finance report; no vote, approve, pay or sign",
                CEO_AND_ADESO_IT),
        Setting("scoped-views", "People and access", "what consultants and advisors see",
                "only their own engagement — never the workspace", CEO_AND_ADESO_IT),

        # ---- The agent ----
        Setting("note-taker-name", "The agent", "the name the note-taker introduces itself with",
                "not yet chosen", CEO_ALONE),
        Setting("approved-senders", "The agent", "who may write to ihsan@ihsanfund.org",
                "the approved sender list; everything else is treated as unknown", CEO_AND_ADESO_IT),
        Setting("writing-style-guide", "The agent", "the voice everything is drafted in",
                "the confirmed style guide — plain, direct, no filler", CEO_ALONE),
        Setting("consultation-table", "The agent", "who leads and who is consulted",
                "the shared consultation table", CEO_AND_ADESO_IT),
        Setting("model-switching", "The agent", "how the model layer is run",
                "independent models with the second-model check", CEO_AND_ADESO_IT),
    ]
