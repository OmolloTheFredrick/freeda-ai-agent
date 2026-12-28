"""The generic subpage renderer: uniform invariants across all 75 enumerated pages."""
import pytest

from freeda_core.ihsan_personas.ui.surfaces.subpage import render_subpage, validate_subpage_html


def sample_outputs():
    return [
        {"name": "watch list", "type": "tracker", "classification": "restricted",
         "deals": [{"name": "fisheries JV"}], "note": "plans with dates, or the gap is the headline"},
        {"name": "minutes draft", "type": "draft-document", "classification": "restricted",
         "text": "draft text"},
    ]


def test_every_output_carries_visible_classification():
    html = render_subpage("Watch list", sample_outputs())
    assert 'data-classification="restricted"' in html
    assert validate_subpage_html(html) == []


def test_escalations_arrive_as_a_banner_not_hidden_in_data():
    html = render_subpage("Page", sample_outputs(),
                          escalations=[{"code": "watch-list-deal-without-recovery-plan"}])
    assert "escalation-banner" in html
    assert "watch-list-deal-without-recovery-plan" in html


def test_drafts_are_marked_as_drafts():
    html = render_subpage("Page", sample_outputs())
    assert "Draft — waits for approval." in html


def test_forbidden_actions_are_caught_by_the_validator():
    html = render_subpage("Page", sample_outputs())
    corrupted = html + '<button data-action="release">Release</button>'
    errors = validate_subpage_html(corrupted)
    assert any("release" in e for e in errors)


def test_unknown_output_types_raise():
    with pytest.raises(ValueError, match="unknown output type"):
        render_subpage("Page", [{"name": "x", "type": "invented-type", "classification": "c"}])


def test_rule_notes_render_in_plain_words():
    html = render_subpage("Page", sample_outputs())
    assert "plans with dates" in html


def test_real_handler_outputs_render_cleanly():
    """The architectural point: handlers produce, the renderer displays,
    and the invariants hold across the composition without per-page code."""
    from freeda_core.ihsan_personas.workflow_wave2c import impact_handler, watch_list_handler
    from freeda_core.ihsan_personas.workflow_wave2b import procurement_handler
    for result in (
        impact_handler({"claims": [{"what": "200 jobs", "source": "payroll", "measured": True}]}, {}),
        watch_list_handler({"deals": [{"name": "x", "recovery plan": {"steps": [1], "owner": "ia",
                                                                       "review date": "2027-01-15"}}]}, {}),
        procurement_handler({"purchase": {"amount": 500}, "quotes": []}, {}),
    ):
        html = render_subpage("Composed", result["outputs"], escalations=result.get("escalations"))
        assert validate_subpage_html(html) == []
