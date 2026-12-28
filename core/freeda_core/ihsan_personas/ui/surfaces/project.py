"""The project page — the page each project opens to.

Build List §9: stage bar over the five pipeline stages; seven tabs (Overview,
Notes, Model, Due diligence, Decisions, Contracts, Files), each holding the
full detail so nothing is shown twice; Critical/Important/Routine for the
project itself; the risk-at-a-glance block with its fixed line set; what has
to be true; latest decisions linked to the deal register. A project with no
movement for 14 days reads "Stalled" in red.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from html import escape

from ...escalation import CRITICAL, IMPORTANT, effective_urgency

PIPELINE_STAGES = ("Identified", "Screening", "Due diligence", "Committee", "Legal and close")
TABS = ("Overview", "Notes", "Model", "Due diligence", "Decisions", "Contracts", "Files")
# the risk block's line set is fixed by the spec — the valuation ladder never varies
RISK_LINES = ("risk rating", "quality of evidence", "capital at risk", "break-even",
              "values at 10/15/20/25%", "No minimum return yet")
STALLED_AFTER_DAYS = 14


@dataclass
class ProjectData:
    name: str
    stage: str                          # one of PIPELINE_STAGES
    last_movement: date
    on: date                            # today, injected for testability
    items: list = field(default_factory=list)          # items belonging to this project
    risk: dict = field(default_factory=dict)           # keyed by RISK_LINES entries
    must_be_true: list[str] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)  # from the deal register
    summary: str = ""
    sector: str = ""
    next_step: str = ""
    held_by: str = ""
    updated: str = ""

    def stalled(self) -> bool:
        return (self.on - self.last_movement).days >= STALLED_AFTER_DAYS

    def stage_index(self) -> int:
        if self.stage not in PIPELINE_STAGES:
            raise ValueError(f"'{self.stage}' is not one of the five pipeline stages")
        return PIPELINE_STAGES.index(self.stage)


def render_stage_bar(current: int) -> str:
    cells = []
    for index, name in enumerate(PIPELINE_STAGES):
        state = "done" if index < current else ("current" if index == current else "todo")
        cells.append(f'<span class="stage" data-state="{state}">{escape(name)}</span>')
    return f'<div class="stage-bar">{"".join(cells)}</div>'


def render_project(project: ProjectData) -> str:
    stalled = ' <span class="stalled" data-critical="true">Stalled</span>' if project.stalled() else ""
    tabs = "".join(f'<button class="tab" data-tab="{escape(t)}">{escape(t)}</button>' for t in TABS)

    groups = []
    for label, urgency in (("Critical", CRITICAL), ("Important", IMPORTANT), ("Routine", "routine")):
        group = [i for i in project.items if effective_urgency(i, project.on) == urgency]
        rows = "".join(f'<li data-type="{i.type_label}">{escape(i.title)}</li>' for i in group)
        if group:
            groups.append(f'<section data-group="{label.lower()}"><h2>{label} ({len(group)})</h2><ul>{rows}</ul></section>')

    risk_rows = "".join(
        f'<tr><th>{escape(line)}</th><td>{escape(str(project.risk.get(line, "—")))}</td></tr>'
        for line in RISK_LINES)
    risk = f'<table class="risk-at-a-glance">{risk_rows}</table>'

    truths = "".join(f"<li>{escape(t)}</li>" for t in project.must_be_true)
    truth_block = f'<section data-panel="must-be-true"><h2>What has to be true</h2><ul>{truths}</ul></section>'

    decisions = "".join(
        f'<li>{escape(str(d.get("decision", "")))} — {escape(str(d.get("reason", "")))}</li>'
        for d in project.decisions)
    decision_block = (f'<section data-panel="decisions"><h2>Latest decisions</h2><ul>{decisions}</ul>'
                      f'<a href="#deal-register" data-link="deal-register">deal register</a></section>')

    return f"""<!doctype html>
<html><head><title>Ihsan — {escape(project.name)}</title></head>
<body data-surface="project">
<header><h1>{escape(project.name)}{stalled}</h1>
{render_stage_bar(project.stage_index())}
<nav class="tabs">{tabs}</nav></header>
<main data-tab-showing="Overview">
<p class="summary">{escape(project.summary)}</p>
{"".join(groups)}
{risk}
{truth_block}
{decision_block}
</main>
</body></html>"""


def validate_project_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="project"', "stage-bar", "What has to be true",
                   'data-link="deal-register"', "risk-at-a-glance"):
        if needle not in html:
            violations.append(f"project page missing {needle}")
    if html.count('class="tab"') != 7:
        violations.append("the project page has exactly seven tabs")
    if html.count('class="stage"') != 5:
        violations.append("the stage bar is exactly the five pipeline stages")
    for line in RISK_LINES:
        if line not in html:
            violations.append(f"risk at a glance missing its '{line}' line")
    return violations
