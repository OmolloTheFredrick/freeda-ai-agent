"""The approval-UX kernel: the 15-second undo, the review panel, same-day reports."""

from freeda_core.ihsan_personas.approval_ux import (
    ChairReportLog, DraftCard, ReviewPanel, UndoWindow, UNDO_SECONDS,
)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def test_undo_inside_the_window_cancels():
    clock = Clock()
    window = UndoWindow(clock)
    window.record_approval("s1", {"text": "dear board"}, approver="ceo")
    clock.advance(10)
    assert window.undo("s1") is True
    clock.advance(60)
    assert window.executable("s1", {"text": "dear board"}) is False


def test_after_fifteen_seconds_undo_is_impossible():
    clock = Clock()
    window = UndoWindow(clock)
    window.record_approval("s1", {"text": "x"}, approver="ceo")
    clock.advance(UNDO_SECONDS)
    assert window.undo("s1") is False
    clock.advance(0.1)
    assert window.undo("s1") is False


def test_nothing_sends_before_the_window_closes():
    clock = Clock()
    window = UndoWindow(clock)
    window.record_approval("s1", {"text": "x"}, approver="ceo")
    assert window.executable("s1", {"text": "x"}) is False
    clock.advance(14.9)
    assert window.executable("s1", {"text": "x"}) is False
    clock.advance(0.2)
    assert window.executable("s1", {"text": "x"}) is True


def test_edited_artifact_never_executes_on_the_old_approval():
    clock = Clock()
    window = UndoWindow(clock)
    window.record_approval("s1", {"text": "original"}, approver="ceo")
    clock.advance(60)
    assert window.executable("s1", {"text": "edited"}) is False
    assert window.executable("s1", {"text": "original"}) is True


def test_the_panel_has_no_batch_approve():
    panel = ReviewPanel()
    panel.add(DraftCard("c1", "memo to board", {"text": "one"}))
    panel.add(DraftCard("c2", "reply to partner", {"text": "two"}))
    assert not hasattr(panel, "approve_all")
    assert len(panel.waiting()) == 2
    panel.approve("c1")
    assert not panel.all_decided
    panel.approve("c2")
    assert panel.all_decided


def test_cards_accept_only_the_four_actions():
    card = DraftCard("c1", "t", {})
    for bad in ("send", "ok", "yes", "approve-all"):
        try:
            card.decide(bad)
            raise AssertionError(f"{bad} should be refused")
        except ValueError:
            pass
    card.decide("approve")
    try:
        card.decide("reject")
        raise AssertionError("double decision should be refused")
    except ValueError:
        pass


def test_remind_me_later_is_a_first_class_decision():
    card = DraftCard("c1", "t", {})
    card.decide("remind-me-later")
    assert card.decision == "remind-me-later"


def test_chair_approvals_are_reported_the_same_day():
    log = ChairReportLog()
    assert log.record_approval(approver="ceo", what="memo", on="2026-01-05") is None
    entry = log.record_approval(approver="board-chair", what="CEO expense claim", on="2026-01-05")
    assert entry is not None
    assert log.unreported() == [entry]
    log.mark_reported(entry)
    assert log.unreported() == []
    entry2 = log.record_approval(approver="investment-committee-chair", what="backup approval", on="2026-01-05")
    assert entry2 is not None
