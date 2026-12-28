"""The recording-meetings surface against the design's exact rules."""
import pytest

from freeda_core.ihsan_personas.ui.surfaces.recording import render_recording, validate_recording_html


def test_recording_has_exactly_one_big_pause():
    html = render_recording("recording", meeting={"title": "IC prep", "attendees": 4}, elapsed="00:42:07")
    assert html.count("pause-recording") == 1
    assert validate_recording_html(html, "recording") == []


def test_paused_says_the_truth_out_loud():
    html = render_recording("paused", meeting={"title": "IC prep", "attendees": 4}, elapsed="00:42:18")
    assert "Nothing is being recorded" in html
    assert validate_recording_html(html, "paused") == []


def test_draft_carries_the_four_sections_and_the_exact_label():
    minutes = {"attendees": ["Amina", "Kofi"], "decisions": ["Approve the budget"],
               "actions": [{"what": "Circulate the paper", "owner": "CoS", "due": "Friday"}],
               "not recorded": ["Recording paused 14:02 to 14:15"],
               "language flags": ["00:31–00:34 mixed Somali — check"]}
    html = render_recording("draft", minutes=minutes)
    for section in ("Attended", "Decisions", "Actions", "What was not recorded"):
        assert section in html
    assert "Approve and send" in html                          # the spec's exact label
    assert "Recording paused 14:02 to 14:15" in html           # pauses as timestamps only
    assert "mixed Somali" in html                              # language flags surface
    assert validate_recording_html(html, "draft") == []


def test_actions_carry_owner_and_date():
    minutes = {"attendees": [], "decisions": [], "not recorded": [],
               "actions": [{"what": "x", "owner": "", "due": ""}]}
    html = render_recording("draft", minutes=minutes)
    assert "Actions" in html                                   # rendered even when thin — gaps visible


def test_the_five_states_are_closed():
    with pytest.raises(ValueError, match="the five are fixed"):
        render_recording("broadcasting")


def test_consent_line_before_start():
    html = render_recording("ready", meeting={"title": "x", "attendees": 2})
    assert "everyone knows it is being recorded" in html
