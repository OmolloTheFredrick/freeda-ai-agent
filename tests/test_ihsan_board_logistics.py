"""Board-logistics checklists: verbatim steps, honest counts, planner leads."""
from datetime import date

import pytest

from freeda_core.ihsan_personas.board_logistics import (
    COMMITTEE_LEAD_WEEKS, COMMITTEE_LATEST_WEEKS, IN_PERSON_LEAD_MONTHS,
    LABELLED_COUNTS, ONLINE_LEAD_WEEKS, MeetingChecklist, step_count,
)
from freeda_core.ihsan_personas.ui.subpage_content import (
    board_checklist_content, _load_checklists, enrichments,
)


def test_in_person_count_reconciles_exactly():
    assert step_count("in-person") == 30 == LABELLED_COUNTS["in-person"]


def test_online_and_committee_counts_are_what_the_data_holds():
    # the mockup labels say 22 and 14; the extracted rows are 23 and 13.
    # the kernel counts the data and the discrepancy is documented, not hidden
    assert step_count("online") == len(
        [s for cl in [MeetingChecklist(kind="online", meeting="x")] for s in cl.steps])
    assert step_count("committee") == 13


def test_verbatim_step_texts():
    cl = MeetingChecklist(kind="in-person", meeting="Q1")
    names = [s.step for s in cl.steps]
    assert "Printed packs: a numbered copy for every member" in names
    assert "Minutes adopted at the next meeting and marked Final" in names
    assert "Per diems paid to travelling members" in names


def test_year_planner_leads():
    assert IN_PERSON_LEAD_MONTHS == 3
    assert ONLINE_LEAD_WEEKS == 6
    assert COMMITTEE_LEAD_WEEKS == 6 and COMMITTEE_LATEST_WEEKS == 5


def test_unknown_steps_are_errors():
    cl = MeetingChecklist(kind="online", meeting="Q2")
    with pytest.raises(ValueError, match="no step"):
        cl.mark("Invented step", "done")


def test_seeded_q1_matches_the_spec_state(tmp_path):
    cl = _load_checklists(tmp_path)["in-person"]
    assert cl.status()["done"] == 13 and cl.status()["of"] == 30
    in_progress = cl.status()["in_progress"]
    assert "CEO report" in in_progress


def test_checklist_renders_on_its_subpage(tmp_path):
    html = board_checklist_content(tmp_path, "in-person")
    assert "13 of 30" in html
    assert "Venue booked" in html and "Per diems paid" in html
    assert html.count('data-state="done"') == 13


def test_enrichment_registry_covers_the_three_checklists(tmp_path):
    paths = enrichments(tmp_path, date(2026, 12, 28))
    assert "/p/my-office/board-committee-meetings/in-person-board-meetings" in paths
    assert "/p/my-office/board-committee-meetings/online-board-meetings" in paths
    assert "/p/my-office/board-committee-meetings/committee-quarterly-meetings" in paths
    # and the routes really exist
    from freeda_core.ihsan_personas.ui.surfaces.subpage import subpage_registry
    for path in paths:
        assert path in subpage_registry(), path
