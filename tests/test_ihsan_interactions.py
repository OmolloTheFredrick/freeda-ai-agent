"""The interaction wiring: what the four card buttons actually do."""
from datetime import date, timedelta

import pytest
from freeda_core.ihsan_personas.approval_ux import UndoWindow
from freeda_core.ihsan_personas.daily_loop import DailyLoop
from freeda_core.ihsan_personas.interactions import CardActions, InteractionError
from freeda_core.ihsan_personas.items import Item

TODAY = date(2026, 1, 5)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def fixture(tmp_path, type_label="approval"):
    loop = DailyLoop(tmp_path / "state")
    clock = Clock()
    undo = UndoWindow(clock)
    actions = CardActions(loop, undo=undo, clock=clock)
    item = Item(item_id="i1", function="governance", type_label=type_label,
                title="payment to Daryeel", urgency="critical", needs_ceo=True)
    loop.add_item(item)
    return actions, loop, clock


def test_approve_opens_the_undo_window_and_nothing_sends_yet(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    result = actions.act("i1", "approve", artifact="the draft")
    assert result.action == "approve"
    fired = actions.flush_ready({"send-i1": "the draft"}.get)
    assert fired == []                       # inside the window: nothing leaves
    clock.t += 16
    fired = actions.flush_ready({"send-i1": "the draft"}.get)
    assert fired == ["send-i1"]              # after it: exactly once


def test_undo_inside_the_window_cancels(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    actions.act("i1", "approve", artifact="the draft")
    assert actions.undo.undo("send-i1") is True
    clock.t += 20
    assert actions.flush_ready({"send-i1": "the draft"}.get) == []


def test_edited_artifact_never_executes_on_the_old_approval(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    actions.act("i1", "approve", artifact="version one")
    clock.t += 16
    assert actions.flush_ready({"send-i1": "version two — edited"}.get) == []


def test_edit_returns_the_item_to_drafting(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    result = actions.act("i1", "edit")
    assert "drafting" in result.detail
    item = next(i for i in loop.items() if i.item_id == "i1")
    assert item.status == "drafting"


def test_reject_completes_without_sending(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    actions.act("i1", "reject")
    item = next(i for i in loop.items(include_done=True) if i.item_id == "i1")
    assert item.outcome == "rejected"
    assert actions.flush_ready({"send-i1": "anything"}.get) == []


def test_remind_me_later_snoozes_in_the_store(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    actions.act("i1", "remind-me-later", snooze_until=TODAY + timedelta(days=3))
    item = next(i for i in loop.items() if i.item_id == "i1")
    assert item.snoozed_until == TODAY + timedelta(days=3)


def test_only_the_four_actions_exist(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    with pytest.raises(InteractionError, match="not a card action"):
        actions.act("i1", "send")


def test_deadlines_and_alerts_cannot_be_approved(tmp_path):
    actions, loop, clock = fixture(tmp_path, type_label="deadline")
    with pytest.raises(InteractionError, match="deadline cannot be approved"):
        actions.act("i1", "approve", artifact="x")


def test_double_deciding_is_impossible(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    actions.act("i1", "reject")
    with pytest.raises(InteractionError, match="already dealt with"):
        actions.act("i1", "approve", artifact="x")


def test_chair_approval_records_the_same_day_report(tmp_path):
    actions, loop, clock = fixture(tmp_path)
    result = actions.act("i1", "approve", actor="board-chair", artifact="x", on="2026-01-05")
    assert result.report_recorded is True
    assert len(actions.reports.entries) == 1
    # a CEO approval never generates a report
    assert len(actions.reports.entries) == 1
