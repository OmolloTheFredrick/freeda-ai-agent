"""Written resolutions — the directors resolve without a meeting.

The spec's rule is exact: a written resolution passes when every director
has signed. Before signing, each signer answers the conflict question — do
you have an interest in this matter — because a signature without the
question is a signature the governance cannot rely on. Every signature is
recorded with the date and time; the signer gets a copy. Reminders go after
two working days. Nothing here sends anything: this is the record, offline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


class ResolutionError(ValueError):
    pass


@dataclass
class Signatory:
    name: str
    signed_at: datetime | None = None
    conflict_declared: bool = False
    interest_answered: bool = False      # the question must be answered before signing

    @property
    def signed(self) -> bool:
        return self.signed_at is not None


@dataclass
class WrittenResolution:
    resolution_id: str
    title: str
    text: str
    attachments: list = field(default_factory=list)   # [(label, pages)]
    signatories: list = field(default_factory=list)   # [Signatory]
    due: str = ""

    def answer_interest(self, name: str, has_interest: bool) -> None:
        signer = self._signer(name)
        signer.interest_answered = True
        signer.conflict_declared = has_interest

    def sign(self, name: str, when: datetime) -> None:
        signer = self._signer(name)
        if not signer.interest_answered:
            raise ResolutionError(
                "the conflict question comes first — a signature without it is not a signature")
        if signer.signed:
            raise ResolutionError(f"{name} has already signed")
        signer.signed_at = when

    def _signer(self, name: str) -> Signatory:
        for signer in self.signatories:
            if signer.name == name:
                return signer
        raise ResolutionError(f"{name} is not a signatory of this resolution")

    def passed(self) -> bool:
        """It passes when all the directors have signed — not a majority, all."""
        return bool(self.signatories) and all(s.signed for s in self.signatories)

    def status(self) -> dict:
        signed = sum(1 for s in self.signatories if s.signed)
        return {"signed": signed, "of": len(self.signatories), "passed": self.passed(),
                "outstanding": [s.name for s in self.signatories if not s.signed]}


def demo_resolution() -> WrittenResolution:
    """The spec's own illustrative resolution: the bank account for the new
    company, three of five signed, the viewer not yet."""
    from datetime import datetime as dt
    resolution = WrittenResolution(
        resolution_id="wr-bank-account-new-company",
        title="Written resolution: bank account for [new company]",
        text=("IT IS RESOLVED that [new company] opens a bank account with [bank], "
              "with the signatories set out in the attached mandate, and that any two "
              "of the named signatories may release payments."),
        attachments=[("Bank mandate", 2), ("Why it is needed: note from the CEO", 1)],
        due="January 3",
    )
    signed_when = dt(2026, 12, 27, 10, 0)
    for name in ("[Board chair]", "[Investment committee chair]", "Ibrahim Lethome",
                 "[Treasurer]", "You"):
        resolution.signatories.append(Signatory(name=name))
    for name in ("[Board chair]", "[Investment committee chair]", "Ibrahim Lethome"):
        resolution.answer_interest(name, has_interest=False)
        resolution.sign(name, signed_when)
    return resolution
