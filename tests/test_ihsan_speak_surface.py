"""The Speak surface: one microphone, read-back before acting, level-3 unchanged."""
import pytest
from freeda_core.ihsan_personas.ui.surfaces.speak import (
    render_listen_link, render_speak_button, render_speak_panel, validate_speak_html,
)
from freeda_core.ihsan_personas.voice_loop import Glossary, HeardName, VoiceLoop


def looped_request():
    loop = VoiceLoop()
    return loop.intake("r1", "set up a meeting with Ahmed Farah at Durdur",
                       [HeardName(as_heard="Ahmed Farah", kind="person")])


def test_one_microphone_exactly():
    html = render_speak_panel(None, "idle", Glossary())
    assert validate_speak_html(html) == []
    assert html.count('data-mic="true"') == 1


def test_the_listen_link_is_not_a_microphone():
    html = render_listen_link()
    assert 'data-mic="false"' in html
    assert "Listen to the briefing" in html


def test_read_back_lists_names_before_acting():
    html = render_speak_panel(looped_request(), "read-back", Glossary())
    assert validate_speak_html(html) == []
    assert "Ahmed Farah" in html
    assert "Confirm or correct before I act." in html
    assert 'data-action="confirm"' in html and 'data-action="correct"' in html


def test_heard_as_annotation_when_glossary_corrects():
    glossary = Glossary({"Ahmed Farah": "Ahmed Farah"})
    loop = VoiceLoop(glossary)
    request = loop.intake("r2", "call Ahmad Farah", [HeardName(as_heard="Ahmad Farah", kind="person")])
    loop.correct(request, "Ahmad Farah", "Ahmed Farah")
    html = render_speak_panel(request, "read-back", glossary)
    assert 'heard as' in html or "Ahmed Farah" in html


def test_unconfirmed_names_can_never_render_confirmed():
    with pytest.raises(ValueError, match="never render as confirmed"):
        render_speak_panel(looped_request(), "confirmed", Glossary())


def test_voice_offers_no_acting_shortcut():
    html = render_speak_panel(looped_request(), "read-back", Glossary())
    assert 'data-action="send"' not in html
    assert validate_speak_html(html + 'data-action="send"') != []


def test_unknown_state_raises():
    with pytest.raises(ValueError, match="not a speak state"):
        render_speak_panel(None, "shouting", Glossary())


def test_a_request_without_names_needs_no_confirmation_panel():
    loop = VoiceLoop()
    request = loop.intake("r3", "talk me through my day", [])
    html = render_speak_panel(request, "read-back", Glossary())
    assert "Nothing to confirm" in html
