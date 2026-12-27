"""The voice confirmation loop: repeat-back, corrections, the glossary."""
from freeda_core.ihsan_personas.voice_loop import Glossary, HeardName, VoiceLoop, repeat_back_text


def make(loop, names=("Abdi Hassan",), transcript="Call Abdi Hassan about the water deal"):
    return loop.intake("v1", transcript, [HeardName(n, "person") for n in names])


def test_unconfirmed_names_block_acting():
    loop = VoiceLoop()
    req = make(loop)
    assert loop.actionable(req) is False
    loop.confirm(req)
    assert loop.actionable(req) is True


def test_no_names_means_nothing_to_confirm():
    loop = VoiceLoop()
    req = loop.intake("v1", "prepare the weekly briefing", [])
    assert loop.actionable(req) is True  # no names: nothing to mishear


def test_repeat_back_shows_full_names():
    loop = VoiceLoop()
    req = make(loop)
    text = repeat_back_text(req, loop.glossary)
    assert "Abdi Hassan" in text
    assert "Confirm or correct" in text


def test_corrections_teach_the_glossary_permanently():
    loop = VoiceLoop()
    first = make(loop, names=("Abdi Hassen",))  # misheard
    loop.correct(first, "Abdi Hassen", "Abdi Hassan")
    loop.confirm(first)
    # a later note with the same mishearing is corrected before it is even shown
    second = make(loop, names=("Abdi Hassen",), transcript="Email Abdi Hassen tomorrow")
    assert second.names[0].in_glossary is True
    text = repeat_back_text(second, loop.glossary)
    assert "Abdi Hassan" in text
    # but repeat-back still happens: the glossary reduces mistakes, it never skips the rule
    assert loop.actionable(second) is False


def test_corrections_apply_to_the_transcript_for_downstream_work():
    loop = VoiceLoop()
    req = make(loop, names=("Sahra Ali",), transcript="Set up a meeting with Sahra Ali next week")
    loop.correct(req, "Sahra Ali", "Sahra Cali")
    fixed = loop.apply_corrections(req)
    assert "Sahra Cali" in fixed
    assert "Sahra Ali" not in fixed


def test_the_glossary_is_plain_data():
    g = Glossary({"abdi hassen": "Abdi Hassan"})
    assert g.correct("Abdi Hassen") == "Abdi Hassan"
    assert g.correct("someone else") == "someone else"
