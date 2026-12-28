"""The approval-UX kernel — undo windows, review panels, same-day reporting.

Build List §4/§16 and the controlled approval_ux_rules: every approval and
send carries 15 seconds to undo, in workspace, phone and portal alike. The
exact draft comes first, then Approve / Edit / Reject / Remind me later.
"Approve all" never means blind batch approval: it opens one review panel
listing every draft, and each is decided on its own. Every approval by the
board chair or committee chair is reported to the CEO the same day. And the
three actions stay distinct: approve (in the app) is not sign (e-signature)
is not release-money (at the bank, personal tokens) — this module only ever
performs the first.

Everything takes an injectable clock so the undo window is testable without
sleeping.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .audit import digest

UNDO_SECONDS = 15  # controlled: authority.json approval_ux_rules.undo_seconds

# the CEO's choices on any card; nothing else exists
CARD_ACTIONS = frozenset({"approve", "edit", "reject", "remind-me-later"})


@dataclass
class PendingSend:
    """One approved send inside its undo window."""

    send_id: str
    artifact_hash: str
    approved_by: str
    approved_at: float
    undone: bool = False

    def undoable_at(self, now: float) -> bool:
        return not self.undone and now < self.approved_at + UNDO_SECONDS

    def executable_at(self, now: float) -> bool:
        """A send can only leave once the undo window has fully closed."""
        return not self.undone and now >= self.approved_at + UNDO_SECONDS


class UndoWindow:
    """The 15-second undo rule for every approval and send."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._pending: dict[str, PendingSend] = {}

    def record_approval(self, send_id: str, artifact: Any, *, approver: str) -> PendingSend:
        """The moment of approval: the clock starts. Nothing has been sent yet."""
        pending = PendingSend(send_id=send_id, artifact_hash=digest(artifact),
                              approved_by=approver, approved_at=self.clock())
        self._pending[send_id] = pending
        return pending

    def seconds_left(self, send_id: str) -> int | None:
        """How much of the undo window remains, or None when undo is not
        possible — never recorded, already undone, or the window closed."""
        pending = self._pending.get(send_id)
        if pending is None or not pending.undoable_at(self.clock()):
            return None
        return max(0, int(pending.approved_at + UNDO_SECONDS - self.clock()))

    def undo(self, send_id: str) -> bool:
        """Undo inside the window cancels the send entirely. Outside it, the
        moment has passed — undo is impossible, not merely discouraged."""
        pending = self._pending.get(send_id)
        if pending is None or not pending.undoable_at(self.clock()):
            return False
        pending.undone = True
        return True

    def executable(self, send_id: str, artifact: Any) -> bool:
        """Whether the send may happen now: window closed, not undone, and the
        artifact is still exactly what was approved."""
        pending = self._pending.get(send_id)
        if pending is None or not pending.executable_at(self.clock()):
            return False
        return pending.artifact_hash == digest(artifact)


@dataclass
class DraftCard:
    """One draft waiting for the CEO, with the exact artifact visible first."""

    card_id: str
    title: str
    artifact: Any
    decision: str | None = None
    decided: bool = False

    def decide(self, action: str) -> None:
        if action not in CARD_ACTIONS:
            raise ValueError(f"'{action}' is not one of the card actions")
        if self.decided:
            raise ValueError("card already decided")
        self.decision = action
        self.decided = True


class ReviewPanel:
    """One panel listing every waiting draft — what 'Approve all' opens.

    The panel is the anti-pattern killer: batch approval without review is
    impossible because there is no such operation. The CEO walks the cards;
    each gets its own decision. A card she skips stays undecided and waiting.
    """

    def __init__(self) -> None:
        self.cards: list[DraftCard] = []

    def add(self, card: DraftCard) -> None:
        self.cards.append(card)

    def waiting(self) -> list[DraftCard]:
        return [c for c in self.cards if not c.decided]

    def approve(self, card_id: str) -> None:
        """Approve one card in the panel — the only way anything is approved."""
        for card in self.cards:
            if card.card_id == card_id:
                card.decide("approve")
                return
        raise KeyError(f"no card {card_id}")

    @property
    def all_decided(self) -> bool:
        return not self.waiting()


@dataclass
class SameDayReport:
    """One line reporting a chair's approval to the CEO, due the same day."""

    approver: str
    what: str
    on: str
    reported_to_ceo: bool = False


class ChairReportLog:
    """Every approval by the board chair or committee chair is reported to the
    CEO the same day. The log is the mechanism; same-day delivery is the rule."""

    CHAIRS = frozenset({"board-chair", "investment-committee-chair", "committee-chair"})

    def __init__(self) -> None:
        self.entries: list[SameDayReport] = []

    def record_approval(self, *, approver: str, what: str, on: str) -> SameDayReport | None:
        """CEO approvals need no report; chair approvals always do."""
        if approver not in self.CHAIRS:
            return None
        entry = SameDayReport(approver=approver, what=what, on=on)
        self.entries.append(entry)
        return entry

    def unreported(self) -> list[SameDayReport]:
        return [e for e in self.entries if not e.reported_to_ceo]

    def mark_reported(self, entry: SameDayReport) -> None:
        entry.reported_to_ceo = True
