"""The board portal access model — who sees what, structurally.

Master spec Part 3: the roster is fixed and the scopes are not negotiable.
Kaplan & Stratton as company secretary handles packs, minutes and resolutions
but never messages. The Adeso CFO sees Audit and Risk papers and the group
finance report — no vote, no approve, no pay, no sign. The CEO attends
without a vote. Members-only threads are invisible to the CEO, the agent and
Adeso IT — privacy that stops at the operator is not privacy. Access ends
the same day a member leaves. Declared conflicts exclude a member from the
affected papers automatically — a conflict you must remember to enforce is
a conflict you will forget to enforce.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# the roster's fixed roles — each carries what it may do, never more
ROLES = {
    "board-chair": {"vote": True, "sign": True, "messages": True, "papers": "all"},
    "treasurer": {"vote": True, "sign": True, "messages": True, "papers": "all"},
    "member": {"vote": True, "sign": True, "messages": True, "papers": "all"},
    "ic-chair": {"vote": True, "sign": True, "messages": True, "papers": "all"},
    "sharia-lead": {"vote": True, "sign": False, "messages": True, "papers": "all"},
    "ceo": {"vote": False, "sign": False, "messages": True, "papers": "all"},   # attends without a vote
    "adeso-cfo": {"vote": False, "sign": False, "messages": False, "papers": "audit-and-risk"},
    "company-secretary": {"vote": False, "sign": False, "messages": False, "papers": "governance"},
}

# what each paper scope contains
PAPER_SCOPES = {
    "all": "everything",
    "audit-and-risk": "audit and risk papers and the group finance report",
    "governance": "packs, minutes and resolutions",
}

MAX_DIRECTORS = 9          # the articles cap — confirm at restructure


class PortalAccessError(ValueError):
    pass


@dataclass
class Member:
    name: str
    role: str
    active: bool = True
    signed_in: bool = False
    declared_conflicts: list = field(default_factory=list)   # matter keys the member is conflicted on

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise PortalAccessError(f"unknown portal role '{self.role}'")


@dataclass
class PortalRoster:
    members: list = field(default_factory=list)

    def add(self, member: Member) -> None:
        self.members.append(member)

    def directors(self) -> list[Member]:
        return [m for m in self.members if ROLES[m.role]["vote"] and m.active]

    def cap_check(self) -> dict:
        count = len(self.directors())
        return {"directors": count, "cap": MAX_DIRECTORS, "within_cap": count <= MAX_DIRECTORS}

    def revoke_same_day(self, name: str) -> None:
        """Access ends the day the role ends — not at the next review."""
        for m in self.members:
            if m.name == name:
                m.active = False
                return
        raise PortalAccessError(f"no member '{name}'")


def may(member: Member, action: str) -> bool:
    """One question, one answer: may this member do this thing. Inactive
    members may do nothing — revocation is immediate, not eventual."""
    if not member.active:
        return False
    scope = ROLES[member.role]
    if action in ("vote", "sign", "messages"):
        return bool(scope[action])
    if action in ("approve", "pay"):
        # approve and pay are never widened beyond vote-and-sign holders
        return bool(scope["vote"] and scope["sign"])
    raise PortalAccessError(f"unknown action '{action}'")


def visible_papers(member: Member, papers: list[dict]) -> list[dict]:
    """The papers a member sees: their role scope, minus anything they are
    conflicted on. The exclusion is automatic — the system does the
    remembering."""
    if not member.active:
        return []
    scope = ROLES[member.role]["papers"]
    out = []
    for paper in papers:
        kind = paper.get("kind", "")
        if scope == "audit-and-risk" and kind not in ("audit-and-risk", "group-finance"):
            continue
        if scope == "governance" and kind not in ("pack", "minutes", "resolutions"):
            continue
        if paper.get("matter") and paper["matter"] in member.declared_conflicts:
            continue                      # declared conflict: auto-excluded
        out.append(paper)
    return out


def thread_visible_to(member: Member, thread: dict) -> bool:
    """Members-only threads are invisible to the CEO, the agent and Adeso IT.
    Private threads are visible to their participants only. The agent is not
    a member — it reads nothing here except messages addressed to the CEO."""
    kind = thread.get("kind", "group")
    if kind == "group":
        return bool(ROLES[member.role]["messages"])
    if kind == "members-only":
        return ROLES[member.role]["vote"] and member.role != "ceo"
    if kind == "private":
        return member.name in thread.get("participants", [])
    return False


# the spec's rule, verbatim: no decisions in messages. decisions are not made
# in messages.
# a message can ask, inform, remind — it cannot resolve. the test is whether
# the message purports to decide something binding; when it does, the rule
# sends it back and points at where decisions actually live.
DECISION_PHRASES = ("it is resolved", "we hereby approve", "i hereby approve",
                    "consider it approved", "this email approves", "decided: we will",
                    "as decided in this thread")


def message_may_carry(text: str) -> dict:
    """Whether a message may carry what it carries. Decisions live in
    resolutions, votes and the chair's approvals — never in a thread, because
    a thread is not the record the governance can rely on."""
    lowered = text.lower()
    for phrase in DECISION_PHRASES:
        if phrase in lowered:
            return {"allowed": False,
                    "reason": "decisions are not made in messages — that is what "
                              "resolutions, votes and approvals are for"}
    return {"allowed": True}
