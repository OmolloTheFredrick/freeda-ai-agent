"""The 14-stage establishment tracker against the Workflows reference table."""
import pytest

from freeda_core.ihsan_personas.establishment import (STAGES, EstablishmentError,
                                                      EstablishmentTracker)


def test_exactly_fourteen_stages_in_the_spec_order():
    assert len(STAGES) == 14
    assert STAGES[0][0] == "Structure"
    assert STAGES[4][0] == "Governance"
    assert STAGES[13][0] == "Handover check"
    assert [s[0] for s in STAGES] == [
        "Structure", "Incorporation", "Registrations and licences", "Banking",
        "Governance", "Finance set-up", "Policies", "SOPs", "People",
        "Contracts and suppliers", "Insurance and risk", "Reporting go-live",
        "First 100 days", "Handover check",
    ]


def test_every_stage_names_who_acts():
    for name, what, who in STAGES:
        assert who, f"stage {name} has no actor — the agent prepares, people act"


def test_acquired_companies_replace_stage_one():
    t = EstablishmentTracker(company="[acquired company]", acquired=True)
    assert t.stage_names()[0] == "Gap assessment and alignment plan"
    new_build = EstablishmentTracker(company="[new company]")
    assert new_build.stage_names()[0] == "Structure"


def test_handover_requires_every_stage_complete():
    t = EstablishmentTracker(company="[new company]")
    for stage in t.stage_names()[:-1]:
        t.mark(stage, "complete")
    check = t.sign_off_check()
    assert not check["ready"]
    assert check["incomplete"] == ["Handover check"]
    t.mark("Handover check", "complete")
    assert t.sign_off_check()["ready"]


def test_basically_done_is_not_done():
    t = EstablishmentTracker(company="[new company]")
    for stage in t.stage_names():
        t.mark(stage, "complete")
    t.mark("Insurance and risk", "in-progress")   # one loose thread
    check = t.sign_off_check()
    assert not check["ready"] and "basically done is not done" in check["note"]


def test_unknown_stages_and_states_raise():
    t = EstablishmentTracker(company="[new company]")
    with pytest.raises(EstablishmentError):
        t.mark("Marketing", "complete")           # no fifteenth stage
    with pytest.raises(EstablishmentError):
        t.mark("Structure", "almost-there")       # no vibes-based states


def test_status_reports_progress_and_current_stage():
    t = EstablishmentTracker(company="[new company]")
    t.mark("Structure", "complete")
    t.mark("Incorporation", "in-progress")
    status = t.status()
    assert status["complete"] == 1 and status["of"] == 14
    assert status["current_stage"] == "Incorporation"
