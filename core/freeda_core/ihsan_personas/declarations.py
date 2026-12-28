"""Declarations of interest — the annual honesty the conflicts stand on.

The spec's rule: once a year, and again whenever something changes, every
board member declares what could affect — or look as if it affects — their
judgement. Every board member, the CEO and the Chief of Staff function can
see the declarations: they are not secret, they are the point. And the rule
with teeth: if an interest touches a deal, the member is left out of
discussions on that deal automatically — the exclusion is not a favour
someone grants, it falls out of the record.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


class DeclarationError(ValueError):
    pass


CATEGORIES = ("Directorships", "Shareholdings", "Family and close ties",
              "Gifts and hospitality")


@dataclass
class Interest:
    category: str
    detail: str

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise DeclarationError(f"'{self.category}' is not a declaration category")
        if not self.detail.strip():
            raise DeclarationError("an interest without a detail is not an interest")


@dataclass
class Declaration:
    member: str
    year: int
    interests: list[Interest] = field(default_factory=list)
    signed_on: date | None = None
    # matters this member is out of because of what they declared — the
    # automatic exclusion, keyed by the matter (a resolution, a deal)
    exclusions: list[str] = field(default_factory=list)

    @property
    def signed(self) -> bool:
        return self.signed_on is not None

    def add(self, category: str, detail: str) -> Interest:
        if self.signed:
            raise DeclarationError(
                "signed declarations do not grow — a change is a new declaration, "
                "because the old one is the record of what was true when you signed")
        interest = Interest(category=category, detail=detail)
        self.interests.append(interest)
        return interest

    def sign(self, on: date) -> None:
        if self.signed:
            raise DeclarationError("already signed")
        if not self.interests:
            raise DeclarationError(
                "signing an empty declaration says nothing — declare, or state "
                "that there is nothing to declare")
        self.signed_on = on

    def exclude_from(self, matter: str) -> None:
        """The automatic consequence: an interest touches a matter, the member
        is out of it — recorded here, read by the portal access kernel."""
        if matter not in self.exclusions:
            self.exclusions.append(matter)


def visible_to(role: str) -> bool:
    """Every board member, the CEO and the Chief of Staff function — no one
    else, and never the outside."""
    return role in ("member", "board-chair", "treasurer", "ic-chair", "sharia-lead",
                    "ceo", "chief-of-staff")


def apply_declarations(roster, declarations: list[Declaration]) -> dict:
    """The automatic consequence, wired: whatever a signed declaration excludes
    the member from becomes a declared conflict on their roster entry, and the
    access kernel does the rest — papers hide, resolutions exclude, no one has
    to remember. Unsigned declarations carry no weight: they are drafts, not
    the record."""
    applied = []
    for declaration in declarations:
        if not declaration.signed:
            continue
        for member in roster.members:
            if member.name != declaration.member:
                continue
            for matter in declaration.exclusions:
                if matter not in member.declared_conflicts:
                    member.declared_conflicts.append(matter)
                    applied.append({"member": member.name, "excluded_from": matter})
    return {"applied": applied}
