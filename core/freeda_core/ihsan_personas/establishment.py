"""The 14-stage new-company establishment tracker — verbatim from the
Workflows and Controls reference table.

A company is built in sequence, and the sequence is the control: banking
before governance is how you get accounts nobody oversees. The agent prepares
and tracks every stage; the named humans act. Two rules the table fixes:
for companies Ihsan acquires or invests in, stage 1 is replaced by a gap
assessment against Ihsan standards plus an alignment plan; and the handover
check requires every stage confirmed complete before CEO sign-off — a
company that is 'basically done' is not done.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# the reference table, verbatim — (stage, what the agent prepares and tracks, who acts)
STAGES: tuple[tuple[str, str, str], ...] = (
    ("Structure", "options paper on legal form, jurisdiction, which Ihsan company holds it, ownership and tax", "CEO with legal and tax advisors"),
    ("Incorporation", "document checklist; draft articles and shareholder or JV agreement; filings tracked", "lawyer files"),
    ("Registrations and licences", "every registration and licence needed, with deadlines in the compliance calendar", "local agent or lawyer"),
    ("Banking", "account opening checklist; signatory and approval-limit matrix", "CEO and signatories"),
    ("Governance", "board composition, first resolutions, delegation of authority, reporting line", "board"),
    ("Finance set-up", "company set up in the ERP with group chart of accounts, opening budget and month-end timetable", "accountant or bookkeeper"),
    ("Policies", "group policies adopted with local adjustments", "board"),
    ("SOPs", "procedures for the business type", "business manager reviews"),
    ("People", "organisation chart, job descriptions, pay bands, contracts, payroll", "CEO and business manager"),
    ("Contracts and suppliers", "templates, approved suppliers, procurement thresholds", "business manager"),
    ("Insurance and risk", "insurance needs and quotes; first risk register", "CEO approves cover"),
    ("Reporting go-live", "sector KPIs, monthly reporting template, first reporting date", "business manager"),
    ("First 100 days", "100-day plan with milestones and weekly progress report", "business manager; CEO reviews"),
    ("Handover check", "every stage confirmed complete", "CEO signs off"),
)

ACQUIRED_STAGE_ONE = ("Gap assessment and alignment plan",
                      "gap assessment against Ihsan standards, and the alignment plan",
                      "CEO with legal and tax advisors")


class EstablishmentError(ValueError):
    pass


@dataclass
class StageProgress:
    stage: str
    state: str = "not-started"        # not-started | in-progress | complete
    note: str = ""


@dataclass
class EstablishmentTracker:
    """One company's progress through the fourteen stages."""
    company: str
    acquired: bool = False            # acquired/invested companies replace stage 1
    progress: list = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.progress:
            stages = list(STAGES)
            if self.acquired:
                stages[0] = ACQUIRED_STAGE_ONE
            self.progress = [StageProgress(stage=name) for name, _, _ in stages]

    def stage_names(self) -> list[str]:
        return [p.stage for p in self.progress]

    def mark(self, stage: str, state: str, note: str = "") -> None:
        for p in self.progress:
            if p.stage == stage:
                if state not in ("not-started", "in-progress", "complete"):
                    raise EstablishmentError(f"'{state}' is not a stage state")
                p.state = state
                p.note = note
                return
        raise EstablishmentError(f"no stage '{stage}' — the fourteen are fixed")

    def sign_off_check(self) -> dict:
        """The handover rule: every stage confirmed complete before the CEO
        signs off. Returns the gaps, because the gaps are the answer."""
        incomplete = [p.stage for p in self.progress if p.state != "complete"]
        return {"ready": not incomplete, "incomplete": incomplete,
                "note": "a company that is basically done is not done" if incomplete else
                        "every stage confirmed — the CEO signs off"}

    def status(self) -> dict:
        done = sum(1 for p in self.progress if p.state == "complete")
        current = next((p.stage for p in self.progress if p.state != "complete"), None)
        return {"company": self.company, "complete": done, "of": len(self.progress),
                "current_stage": current, "acquired": self.acquired}
