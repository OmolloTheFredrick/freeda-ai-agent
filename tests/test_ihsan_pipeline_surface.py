"""The pipeline table: stage, next step, who holds it, stalled, declined."""
from datetime import date, timedelta

from freeda_core.ihsan_personas.ui.surfaces.pipeline import render_pipeline, validate_pipeline_html
from freeda_core.ihsan_personas.ui.surfaces.project import ProjectData

TODAY = date(2026, 1, 19)


def project(name, stage="Screening", days_still=3, **kw):
    kw["last_movement"] = TODAY - timedelta(days=days_still)
    return ProjectData(name=name, stage=stage, on=TODAY, **kw)


def test_empty_pipeline_holds_the_contract():
    html = render_pipeline([])
    assert validate_pipeline_html(html) == []


def test_rows_carry_the_four_columns():
    p = project("Durdur Water")
    p.next_step = "county grant letter"
    p.held_by = "Investment Analyst"
    html = render_pipeline([p])
    assert "county grant letter" in html
    assert "Investment Analyst" in html
    assert 'data-stage="Screening"' in html


def test_stalled_marks_only_the_stalled_rows():
    moving = project("moving deal", days_still=5)
    stuck = project("stuck deal", days_still=16)
    html = render_pipeline([moving, stuck])
    assert 'data-project="stuck deal" data-stalled="true"' in html
    assert 'data-project="moving deal" data-stalled="false"' in html


def test_declined_deals_keep_reason_and_date():
    declined = [{"deal": "Kismayo cold chain", "reason": "unit economics fail at scale",
                 "date": "2025-11-02"}]
    html = render_pipeline([], declined)
    assert "Kismayo cold chain" in html
    assert "unit economics fail at scale" in html
    assert "2025-11-02" in html


def test_rows_open_the_project_page():
    html = render_pipeline([project("Durdur Water")])
    assert 'data-open="project"' in html


def test_rows_ordered_by_pipeline_stage():
    late = project("late stage", stage="Committee")
    early = project("early stage", stage="Identified")
    html = render_pipeline([late, early])
    assert html.index("early stage") < html.index("late stage")
