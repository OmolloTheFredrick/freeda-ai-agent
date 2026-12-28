"""W4: consent before recording, paused means nothing captured, minutes within the hour."""
from datetime import datetime, timedelta

import pytest
from freeda_core.ihsan_personas.minutes import (
    DraftMinutes, MinutesError, RecordingSession, check_timeline,
)

NOW = datetime(2026, 1, 19, 14, 0)


def test_no_recording_without_the_consent_tick():
    session = RecordingSession("board call")
    with pytest.raises(MinutesError, match="Everyone knows it is being recorded"):
        session.start()
    session.consent_confirmed = True
    session.start()
    assert session.is_capturing() is True


def test_paused_means_nothing_is_being_recorded():
    session = RecordingSession("board call", consent_confirmed=True)
    session.start()
    session.pause()
    assert session.is_capturing() is False
    assert session.state == "paused"
    session.resume()
    assert session.is_capturing() is True


def test_only_recording_pauses_and_only_paused_resumes():
    session = RecordingSession("x", consent_confirmed=True)
    with pytest.raises(MinutesError):
        session.pause()
    session.start()
    with pytest.raises(MinutesError):
        session.resume()  # it is recording, not paused


def test_draft_minutes_within_the_hour():
    draft = DraftMinutes("board call", attended=["Amina", "Ibrahim"],
                         decisions=["the budget is approved"],
                         actions=[{"owner": "CEO", "what": "circulate the resolution", "due": "Jan 22"}],
                         drafted_at=NOW + timedelta(minutes=45), recording_stopped_at=NOW)
    assert draft.within_the_hour() is True
    late = DraftMinutes("x", [], [], [], drafted_at=NOW + timedelta(hours=2),
                        recording_stopped_at=NOW)
    assert late.within_the_hour() is False


def test_the_template_shape_is_fixed():
    draft = DraftMinutes("board call", attended=["Amina"], decisions=["d1"],
                         actions=[{"owner": "CEO", "what": "w1", "due": "Jan 22"}],
                         drafted_at=NOW, recording_stopped_at=NOW)
    text = draft.render_template()
    assert "## Attended" in text and "## Decisions" in text and "## Actions" in text
    assert "Amina" in text and "d1" in text and "CEO: w1 (due Jan 22)" in text


def test_the_seven_day_check_timeline():
    meeting = datetime(2026, 1, 5, 10, 0)
    assert check_timeline(meeting, False, False, meeting + timedelta(days=6)) == []
    breaches = check_timeline(meeting, False, True, meeting + timedelta(days=8))
    assert breaches == ["the chair has not checked the minutes within 7 days"]
    both = check_timeline(meeting, False, False, meeting + timedelta(days=8))
    assert len(both) == 2
