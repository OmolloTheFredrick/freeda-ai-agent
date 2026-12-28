"""W7.5: her voice — confirmed before trusted, never-words enforced."""
import pytest
from freeda_core.ihsan_personas.writing_style import (
    StyleError, StyleGuide, derive_style_guide, style_draft,
)

SAMPLES = [
    "Dear Ahmed,\n\nThank you for the figures.\n\nBest regards",
    "Dear Fatima,\n\nFollowing up on our call.\n\nBest regards",
    "Dear Board members,\n\nThe pack is ready.\n\nBest regards",
]


def test_the_guide_is_derived_but_unconfirmed():
    guide = derive_style_guide(SAMPLES)
    assert guide.greeting == "Dear"
    assert guide.sign_off == "Best regards"
    assert guide.confirmed is False


def test_unconfirmed_means_plain_voice_honestly_marked():
    guide = derive_style_guide(SAMPLES)
    result = style_draft("The meeting is confirmed for Tuesday.", "Ahmed", guide)
    assert result["styled"] is False
    assert "not yet confirmed" in result["note"]
    assert "Dear Ahmed" not in result["text"]   # no pretending before confirmation


def test_confirmed_drafts_wrap_in_her_voice():
    guide = derive_style_guide(SAMPLES)
    guide.confirmed = True
    result = style_draft("The meeting is confirmed for Tuesday.", "Ahmed", guide)
    assert result["styled"] is True
    assert result["text"].startswith("Dear Ahmed,")
    assert result["text"].endswith("Best regards")


def test_words_she_never_uses_block_the_draft():
    guide = StyleGuide(confirmed=True, words_she_never_uses=["synergize"])
    with pytest.raises(StyleError, match="never uses"):
        style_draft("Let us synergize on this.", "Ahmed", guide)


def test_per_relationship_overrides():
    guide = StyleGuide(confirmed=True, greeting="Dear", sign_off="Best regards",
                       per_relationship={"board": {"greeting": "Dear", "sign_off": "With respect"}})
    result = style_draft("The papers are ready.", "Chair", guide, relationship="board")
    assert result["text"].startswith("Dear Chair,")  # greeting word + name; the override here is the sign-off
    assert result["text"].endswith("With respect")
