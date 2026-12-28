"""The horizontal progress bars — fed by kernels, never invented."""
import json
from datetime import date

from freeda_core.ihsan_personas.ui.surfaces.stepper import render_stepper
from freeda_core.ihsan_personas.ui.subpage_content import new_companies_content, _load_trackers


def test_done_steps_green_current_coloured_rest_grey():
    steps = [{"name": "One", "state": "complete"}, {"name": "Two", "state": "in-progress"},
             {"name": "Three", "state": "not-started"}]
    html = render_stepper(steps, colour="var(--amber)")
    assert 'data-state="complete"' in html and 'data-state="in-progress"' in html
    assert 'data-state="not-started"' in html
    assert "stepper-step step-done" in html
    assert "step-current" in html


def test_count_line_is_the_honest_summary():
    html = render_stepper([{"name": "A", "state": "complete"}] * 3
                          + [{"name": "B", "state": "not-started"}] * 11,
                          label="Setting up")
    assert "3 of 14" in html
    assert 'data-steps="14"' in html and 'data-done="3"' in html


def test_new_companies_page_renders_the_seeded_trackers(tmp_path):
    html = new_companies_content(tmp_path, date(2026, 12, 28))
    assert html.count("stepper-track") == 2               # both spec companies
    assert "[New company]" in html and "[Second company]" in html
    assert "4 of 14" in html                              # stage 5 in progress = 4 done
    assert "Governance" in html                           # current stage name


def test_tracker_state_persists_across_loads(tmp_path):
    first = _load_trackers(tmp_path)
    first[0].mark("Governance", "complete")
    from freeda_core.ihsan_personas.ui.subpage_content import _save_trackers
    _save_trackers(tmp_path, first)
    again = _load_trackers(tmp_path)
    assert again[0].progress[4].state == "complete"


def test_handover_state_is_the_kernels_not_the_pages(tmp_path):
    # the page never decides completeness — the kernel's sign-off check does
    trackers = _load_trackers(tmp_path)
    check = trackers[0].sign_off_check()
    assert check["ready"] is False and "Governance" in check["incomplete"]
