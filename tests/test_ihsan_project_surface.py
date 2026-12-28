"""The project page: stage bar, seven tabs, risk lines, stalled rule."""
from datetime import date, timedelta

import pytest
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.ui.surfaces.project import (
    PIPELINE_STAGES, ProjectData, render_project, validate_project_html,
)

TODAY = date(2026, 1, 19)


def project(**kw):
    kw.setdefault("name", "Durdur Water")
    kw.setdefault("stage", "Due diligence")
    kw.setdefault("last_movement", TODAY - timedelta(days=3))
    kw.setdefault("on", TODAY)
    return ProjectData(**kw)


def test_page_holds_the_contract():
    html = render_project(project())
    assert validate_project_html(html) == []


def test_the_five_stages_with_current_position():
    html = render_project(project(stage="Due diligence"))
    assert html.count('class="stage"') == 5
    assert 'data-state="current">Due diligence<' in html
    assert 'data-state="done">Screening<' in html
    assert 'data-state="todo">Committee<' in html


def test_fourteen_days_without_movement_reads_stalled():
    assert project(last_movement=TODAY - timedelta(days=13)).stalled() is False
    assert project(last_movement=TODAY - timedelta(days=14)).stalled() is True
    html = render_project(project(last_movement=TODAY - timedelta(days=15)))
    assert "Stalled" in html


def test_unknown_stage_raises():
    with pytest.raises(ValueError, match="not one of the five"):
        project(stage="Closing").stage_index()


def test_risk_lines_are_fixed_and_complete():
    risk = {"risk rating": "medium", "capital at risk": "$250k"}
    html = render_project(project(risk=risk))
    assert "values at 10/15/20/25%" in html
    assert "No minimum return yet" in html
    assert "$250k" in html


def test_project_items_grouped_by_urgency():
    items = [Item(item_id="p1", function="investments", type_label="alert",
                  title="evidence overdue", urgency="critical", needs_ceo=True)]
    html = render_project(project(items=items))
    assert "evidence overdue" in html
    assert "Critical (1)" in html


def test_decisions_link_to_the_deal_register():
    decisions = [{"decision": "approved subject to conditions", "reason": "water demand proven"}]
    html = render_project(project(decisions=decisions))
    assert "water demand proven" in html
    assert 'data-link="deal-register"' in html


def test_what_has_to_be_true_renders():
    html = render_project(project(must_be_true=["the county grant is signed", "tariffs cover opex"]))
    assert "the county grant is signed" in html


def test_pipeline_stage_names_exact():
    assert PIPELINE_STAGES == ("Identified", "Screening", "Due diligence", "Committee", "Legal and close")
