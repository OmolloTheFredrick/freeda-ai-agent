"""The pipeline page — In pipeline, with the Declined tab.

Build List §9: a table over the five stages — stage bar, next step, who holds
it, status. A project with no movement for 14 days turns red ("Stalled") and
the agent chases whoever holds it. The Declined tab keeps every declined deal
with its reason and date. A link to the deal register. Rows open the project
page; nothing on this page decides anything.
"""
from __future__ import annotations

from html import escape

from .project import PIPELINE_STAGES, ProjectData


def render_pipeline(projects: list[ProjectData], declined: list[dict] | None = None) -> str:
    rows = []
    for project in sorted(projects, key=lambda p: p.stage_index()):
        stalled = project.stalled()
        status = "Stalled" if stalled else "moving"
        rows.append(
            f'<tr data-project="{escape(project.name)}" data-stalled="{str(stalled).lower()}">'
            f'<td><a href="#project" data-open="project">{escape(project.name)}</a></td>'
            f'<td data-stage="{escape(project.stage)}">{escape(project.stage)}</td>'
            f'<td>{escape(str(getattr(project, "next_step", "") or "—"))}</td>'
            f'<td>{escape(str(getattr(project, "held_by", "") or "—"))}</td>'
            f'<td class="status" data-status="{status}">{status}</td></tr>')
    table = (f'<table class="pipeline-table"><thead><tr>'
             f"<th>Project</th><th>Stage</th><th>Next step</th><th>Who holds it</th><th>Status</th>"
             f"</tr></thead><tbody>{''.join(rows)}</tbody></table>")

    declined_rows = "".join(
        f'<li data-declined>{escape(str(d.get("deal", "")))} — {escape(str(d.get("reason", "")))} '
        f'({escape(str(d.get("date", "")))})</li>'
        for d in (declined or []))
    declined_tab = (f'<section data-tab="declined"><h2>Declined</h2><ul>{declined_rows}</ul></section>')

    return f"""<!doctype html>
<html><head><title>Ihsan — In pipeline</title></head>
<body data-surface="pipeline">
<header><h1>In pipeline</h1>
<a href="#deal-register" data-link="deal-register">deal register</a></header>
<main>{table}{declined_tab}</main>
</body></html>"""


def validate_pipeline_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="pipeline"', "Who holds it", 'data-tab="declined"',
                   'data-link="deal-register"'):
        if needle not in html:
            violations.append(f"pipeline page missing {needle}")
    return violations
