"""W7.2: meeting setup by voice — repeat-back before drafting, her approval always."""
import pytest
from freeda_core.ihsan_personas.meeting_setup import MeetingSetup, MeetingSetupError
from freeda_core.ihsan_personas.voice_loop import HeardName


def intake(setup=None, names=None):
    setup = setup or MeetingSetup()
    names = names if names is not None else [HeardName(as_heard="Ahmed Farah", kind="person")]
    return setup, setup.intake("r1", "set up a call with Ahmed Farah next week",
                               names, when="next week", purpose="Durdur figures")


def test_unconfirmed_names_block_even_drafting():
    _, result = intake()
    assert result.state == "needs-confirmation"
    assert result.draft is None


def test_confirmed_repeat_back_produces_a_draft_for_her_approval():
    setup, result = intake()
    done = setup.confirmed(result.voice_request, when="next week", purpose="Durdur figures")
    assert done.state == "awaiting-ceo-approval"
    assert done.draft["needs_ceo_approval"] is True
    assert done.draft["who"] == ["Ahmed Farah"]
    assert done.draft["when"] == "next week"


def test_nothing_is_scheduled_directly():
    _, result = intake()
    done_fields = str(result.detail) + str(result.state)
    assert "confirm or correct" in done_fields
    # there is no schedule/send path anywhere in a draft
    setup, result2 = intake()
    done = setup.confirmed(result2.voice_request)
    assert "send" not in done.draft and "scheduled" not in done.draft


def test_corrections_reach_the_draft_not_the_mishearing():
    setup = MeetingSetup()
    result = setup.intake("r2", "call Ahmad Farah", [HeardName(as_heard="Ahmad Farah", kind="person")])
    setup.loop.correct(result.voice_request, "Ahmad Farah", "Ahmed Farah")
    done = setup.confirmed(result.voice_request)
    assert done.draft["who"] == ["Ahmed Farah"]
    assert "Ahmed Farah" in done.draft["from_transcript"]


def test_notes_without_names_need_no_confirmation():
    setup = MeetingSetup()
    result = setup.intake("r3", "block Friday afternoon for the board pack", [])
    assert result.state == "awaiting-ceo-approval"
