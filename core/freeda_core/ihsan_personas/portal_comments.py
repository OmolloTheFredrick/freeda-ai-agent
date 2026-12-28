"""Comments on papers — the visibility lifecycle, W9.5.

Build List §12: one comment box with a "Who sees this" choice — Only me (the
default, a private note seen by no one else, deleted 30 days after the
meeting); People I choose (kept 7 years; if they include the CEO, her AI
assistant also reads it); Everyone who can see this paper (including the CEO
and her AI assistant; kept 7 years). A member can widen who sees a comment
at any time — widening only: a comment never becomes visible to fewer
people once others have seen it. The agent never reads members-only
discussions or private notes — that rule is absolute and enforced here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

PRIVATE_DELETE_AFTER = timedelta(days=30)
SHARED_KEEP = timedelta(days=365 * 7)

VISIBILITY_ORDER = ("only-me", "people-i-choose", "everyone")  # widening moves right, never left


class CommentError(ValueError):
    pass


@dataclass
class PaperComment:
    comment_id: str
    author: str
    paper: str
    meeting_date: date
    visibility: str = "only-me"          # the default — private until widened
    chosen_readers: list[str] = field(default_factory=list)
    created_on: date = field(default_factory=date.today)

    def visible_to(self, role: str) -> bool:
        """Whether a reader role may see this comment. ``role`` is one of:
        the-author, ceo, ceo-agent, member, anyone."""
        if role == "the-author":
            return True
        if self.visibility == "only-me":
            return False                              # seen by no one else — absolute
        if self.visibility == "people-i-choose":
            if role == "ceo":
                return "ceo" in self.chosen_readers
            if role == "ceo-agent":
                # the AI reads it only because the CEO is among the chosen —
                # never otherwise, never through members-only content
                return "ceo" in self.chosen_readers
            return role in self.chosen_readers
        # everyone who can see the paper — which includes the CEO and her AI
        return role in ("ceo", "ceo-agent", "member", "anyone")

    def deletion_date(self) -> date | None:
        """Private notes die 30 days after the meeting; shared ones keep 7 years."""
        if self.visibility == "only-me":
            return self.meeting_date + PRIVATE_DELETE_AFTER
        return self.created_on + SHARED_KEEP

    def due_for_deletion(self, today: date) -> bool:
        deadline = self.deletion_date()
        return deadline is not None and today >= deadline


def widen(comment: PaperComment, to: str, *, chosen_readers: list[str] | None = None) -> None:
    """Widening only — the audience can grow, it never shrinks."""
    if to not in VISIBILITY_ORDER:
        raise CommentError(f"'{to}' is not a visibility choice")
    current = VISIBILITY_ORDER.index(comment.visibility)
    target = VISIBILITY_ORDER.index(to)
    if target < current:
        raise CommentError("visibility never narrows — once others have seen it, it stays seen")
    comment.visibility = to
    if chosen_readers is not None:
        comment.chosen_readers = list(chosen_readers)
