"""Board-logistics checklists — the steps, verbatim from the EA design.

Every board meeting runs on a checklist: 30 labelled steps in person, 22
online, 14 for the quarterly committees. The step texts below are the EA
mockup's own words, extracted verbatim. Honest note: the mockup labels say
30/22/14; counting the extracted rows gives 30/23/13 — the in-person list
reconciles exactly, the online and committee lists each differ by one from
their labels. The kernel counts what the data holds, never the label; the
discrepancy is recorded here rather than silently repaired in either
direction.

Year-planner leads: the in-person checklist starts 3 months before the
meeting, the online one 6 weeks before — the mockup says so in its own
banner text. Quarterly committees meet 6 weeks before the board meeting,
5 at the latest.
"""
from __future__ import annotations

from dataclasses import dataclass, field

IN_PERSON_LEAD_MONTHS = 3
ONLINE_LEAD_WEEKS = 6
COMMITTEE_LEAD_WEEKS = 6          # 5 at the latest
COMMITTEE_LATEST_WEEKS = 5

IN_PERSON_STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("3 months before: venue, hotels and travel", (
        "Venue booked", "Hotel block held for members",
        "Travel plan agreed with the board chair", "Visa letters sent where needed",
        "Board portal updated")),
    ("2 months before: flights", (
        "Flights booked for travelling members", "Flight details filed")),
    ("6 weeks before: committee meetings, planning meeting, papers started", (
        "Both committees' quarterly meetings held", "Planning meeting booked",
        "Regular papers started")),
    ("1 month before: planning meeting and notice", (
        "Planning meeting held with you and the three chairs",
        "Formal notice of the meeting sent")),
    ("3 weeks before: drafts to the three chairs", (
        "Draft agenda and papers to the three chairs", "CEO report",
        "Feedback from the three chairs")),
    ("14 days before: the board pack", (
        "Board pack complete in the board portal",
        "Printed packs: a numbered copy for every member")),
    ("7 days before: logistics note and quorum", (
        "Logistics note sent to members", "Quorum confirmed in the portal",
        "Airport pickups arranged", "Dietary needs collected",
        "Room set and Teams tested", "Reading reminders sent")),
    ("On the day", (
        "Welcome and registration",
        "Meeting held; Teams open for those who cannot travel",
        "Minutes taken by the Chief of Staff", "Packs collected at the end")),
    ("After the meeting", (
        "Per diems paid to travelling members", "Minutes sent to members within 14 days",
        "Minutes adopted at the next meeting and marked Final")),
)

ONLINE_STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("6 weeks before: committee meetings, planning meeting, papers started", (
        "Regular papers started", "Both committees' quarterly meetings held",
        "Planning meeting booked with you and the three chairs")),
    ("1 month before: time, invitations and planning", (
        "A time that suits every member", "Invitations sent, with the Teams link",
        "Host and back-up host chosen",
        "Planning meeting: you and the three chairs", "Formal notice of the meeting")),
    ("3 weeks before: drafts to the three chairs", (
        "Draft agenda and papers to the three chairs", "CEO report",
        "Feedback from the three chairs")),
    ("14 days before: the board pack", (
        "Board pack complete in the board portal", "Members told the pack is complete")),
    ("7 days before: logistics note and checks", (
        "Logistics note sent", "Test call held", "Phone dial-in numbers checked",
        "Quorum confirmed", "Time zone for every member checked")),
    ("On the day", (
        "Host and back-up host join early", "Reminder sent 1 hour before",
        "Meeting held; minutes taken")),
    ("After the meeting", (
        "Minutes sent to members within 14 days",
        "Minutes adopted at the next meeting and marked Final")),
)

COMMITTEE_STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("3 weeks before: planning calls and invitations", (
        "Planning call with each committee chair", "Invitations sent, with the Teams link")),
    ("10 to 7 days before: papers, packs and quorum", (
        "Investment committee papers in", "Audit and risk committee papers in",
        "Packs complete in the board portal", "Quorum confirmed for each committee",
        "Reading reminders")),
    ("On the day", (
        "Investment committee meets",
        "Audit and risk committee meets, with the Adeso CFO attending",
        "Minutes taken")),
    ("After the meetings", (
        "Committee reports go into the board pack", "Minutes sent to members")),
    ("Once a year", (
        "Yearly session of the audit and risk committee with the external auditor",)),
)

CHECKLISTS = {"in-person": IN_PERSON_STEPS, "online": ONLINE_STEPS,
              "committee": COMMITTEE_STEPS}
LABELLED_COUNTS = {"in-person": 30, "online": 22, "committee": 14}


@dataclass
class StepState:
    step: str
    phase: str
    state: str = "not-started"       # not-started | in-progress | done


@dataclass
class MeetingChecklist:
    """One meeting's run through its checklist."""
    kind: str                         # in-person | online | committee
    meeting: str
    steps: list = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.kind not in CHECKLISTS:
            raise ValueError(f"'{self.kind}' is not a checklist kind")
        if not self.steps:
            self.steps = [StepState(step=step, phase=phase)
                          for phase, steps in CHECKLISTS[self.kind] for step in steps]

    def mark(self, step: str, state: str) -> None:
        if state not in ("not-started", "in-progress", "done"):
            raise ValueError(f"'{state}' is not a step state")
        for s in self.steps:
            if s.step == step:
                s.state = state
                return
        raise ValueError(f"no step '{step}' in the {self.kind} checklist")

    def status(self) -> dict:
        done = sum(1 for s in self.steps if s.state == "done")
        late = [s.step for s in self.steps if s.state == "in-progress"]
        return {"meeting": self.meeting, "done": done, "of": len(self.steps),
                "in_progress": late, "phases": len(CHECKLISTS[self.kind])}


def step_count(kind: str) -> int:
    return sum(len(steps) for _, steps in CHECKLISTS[kind])
