"""Written resolutions: all must sign, the conflict question comes first."""
from datetime import datetime

import pytest

from freeda_core.ihsan_personas.resolutions import (
    ResolutionError, Signatory, WrittenResolution, demo_resolution,
)


def test_passes_only_when_every_director_has_signed():
    r = demo_resolution()
    assert not r.passed()
    assert r.status()["signed"] == 3 and r.status()["of"] == 5


def test_the_conflict_question_comes_first():
    r = demo_resolution()
    with pytest.raises(ResolutionError, match="conflict question"):
        r.sign("You", datetime(2026, 12, 28, 9, 0))


def test_signing_after_the_answer_records_the_time():
    r = demo_resolution()
    when = datetime(2026, 12, 28, 9, 0)
    r.answer_interest("You", has_interest=False)
    r.sign("You", when)
    signer = [s for s in r.signatories if s.name == "You"][0]
    assert signer.signed_at == when


def test_double_signing_is_an_error():
    r = demo_resolution()
    with pytest.raises(ResolutionError, match="already signed"):
        r.sign("[Board chair]", datetime(2026, 12, 28))


def test_non_signatories_cannot_sign():
    r = demo_resolution()
    with pytest.raises(ResolutionError, match="not a signatory"):
        r.answer_interest("A stranger", has_interest=False)


def test_declaring_an_interest_is_recorded_not_blocked():
    r = demo_resolution()
    r.answer_interest("[Treasurer]", has_interest=True)
    signer = [s for s in r.signatories if s.name == "[Treasurer]"][0]
    assert signer.conflict_declared is True and signer.interest_answered is True


def test_all_five_signing_passes_it():
    r = demo_resolution()
    for name in ("[Treasurer]", "You"):
        r.answer_interest(name, has_interest=False)
        r.sign(name, datetime(2026, 12, 28))
    assert r.passed() and r.status()["passed"]
