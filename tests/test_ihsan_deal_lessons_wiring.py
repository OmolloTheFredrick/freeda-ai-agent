"""Terminated-deal lessons structurally feed screening — the gate, wired.

The kernel (deal_lessons.py) existed unwired; these tests pin the wiring:
the screening handler consults the lessons of same-sector terminated deals,
and the note cannot proceed while one is unread.
"""
import pytest

from freeda_core.ihsan_personas.workflow_investment import deal_intake_handler
from freeda_core.ihsan_personas.deal_lessons import LessonError, ScreeningReview

BRIEF = ("Cold chain opportunity. Partner: Blue Indian Ocean Fisheries. "
         "Ask USD 1,000,000. Sector: fisheries. independent cost evidence provided. "
         "customer contracts signed. partner verification complete. board return thresholds met.")

DEAD = [{"project": "Red Sea Fisheries JV", "sector": "fisheries", "how_it_ended": "closed",
         "lessons": "cold-chain cost overruns killed the margin"}]


def screen(inputs_extra=None):
    inputs = {"opportunity voice note, email or document": BRIEF}
    inputs.update(inputs_extra or {})
    return deal_intake_handler(inputs, {"plane": None})


def test_unreviewed_lesson_blocks_proceeding():
    result = screen({"terminated deals": DEAD})
    assert result["recommendation"].startswith("Park")
    assert result["lessons"]["complete"] is False
    assert any("unreviewed" in m for m in result["missing"])
    assert "(NOT REVIEWED)" in result["outputs"][0]["text"]


def test_reviewing_the_lesson_lets_the_deal_proceed():
    result = screen({"terminated deals": DEAD,
                     "lesson reviews": {"Red Sea Fisheries JV": "reviewed"}})
    assert result["recommendation"] == "Proceed to model and diligence"
    assert result["lessons"]["complete"] is True
    assert "(reviewed)" in result["outputs"][0]["text"]


def test_a_lesson_may_be_set_aside_only_with_a_reason():
    result = screen({"terminated deals": DEAD,
                     "lesson reviews": {"Red Sea Fisheries JV": "costs have since stabilised"}})
    assert result["lessons"]["complete"] is True
    assert "set aside: costs have since stabilised" in result["outputs"][0]["text"]
    with pytest.raises(LessonError, match="silence is not review"):
        ScreeningReview(deal_id="x", sector="fisheries").set_aside_with_reason("p", "  ")


def test_other_sectors_do_not_gate():
    result = screen({"terminated deals": [
        {"project": "Gedo feedlot", "sector": "livestock", "how_it_ended": "sold",
         "lessons": "feed-price volatility needs a stress case"}]})
    assert result["recommendation"] == "Proceed to model and diligence"


def test_no_terminated_input_means_no_gate_and_no_lessons_section():
    result = screen()
    assert result["recommendation"] == "Proceed to model and diligence"
    assert "Lessons from terminated" not in result["outputs"][0]["text"]


def test_the_terminated_page_carries_the_lessons_column():
    from pathlib import Path
    from freeda_core.ihsan_personas.ui.subpage_content import TERMINATED_DEALS, terminated_content
    html = terminated_content(Path("/tmp"))
    assert "<th>Lessons</th>" in html
    assert "Red Sea Fisheries JV" in html
    assert "which the agent uses when it screens new deals" in html


def test_the_demo_fixture_feeds_the_gate_directly():
    # the same rows the Terminated page renders are the rows the gate reads —
    # page and kernel share one shape, so the visible lesson is the enforced one
    from freeda_core.ihsan_personas.ui.subpage_content import TERMINATED_DEALS
    result = screen({"terminated deals": list(TERMINATED_DEALS)})
    assert result["lessons"]["complete"] is False     # the fisheries lessons are unread
    assert "Red Sea Fisheries JV" in result["outputs"][0]["text"]


def test_the_page_is_a_registered_enrichment():
    from pathlib import Path
    from datetime import date
    from freeda_core.ihsan_personas.ui.subpage_content import enrichments
    paths = enrichments(Path("/tmp/nonexistent-root"), date(2026, 12, 28))
    assert "/p/investments/projects/terminated" in paths
