"""The pipeline page — In pipeline, with the Declined tab.

Build List §9: a table over the five stages — stage bar, next step, who holds
it, status. A project with no movement for 14 days turns red ("Stalled") and
the agent chases whoever holds it. The Declined tab keeps every declined deal
with its reason and date. A link to the deal register. Rows open the project
page; nothing on this page decides anything.
"""
from __future__ import annotations

from html import escape

from .project import PIPELINE_STAGES, ProjectData, render_stage_bar


def render_pipeline(projects: list[ProjectData], declined: list[dict] | None = None) -> str:
    """In pipeline as the mockup draws it: the stage strip with its counts
    across the top, the table with the stage bar inside the row, the status
    pills — Needs you, Stalled, On track — and the 14-day rule stated on the
    page, because the rule belongs where it applies."""
    counts = {stage: 0 for stage in PIPELINE_STAGES}
    for project in projects:
        counts[project.stage] += 1
    strip = ('<div class="stg">' + "".join(
        f'<div class="{"" if count else "z"}"><small>Stage {index + 1}</small>'
        f'<b>{escape(stage)}</b><em>{count or ""}</em></div>'
        for index, (stage, count) in enumerate(counts.items())) + '</div>')

    rows = []
    for project in sorted(projects, key=lambda p: p.stage_index()):
        stalled = project.stalled()
        if stalled:
            status = f'<span class="p r">Stalled {(project.on - project.last_movement).days} days</span>'
        elif any(getattr(item, "needs_ceo", False) for item in project.items):
            status = '<span class="p pu">Needs you</span>'
        else:
            status = '<span class="p ok">On track</span>'
        updated = f'<small>Updated {escape(project.updated)}</small>' if project.updated else ""
        rows.append(
            f'<tr data-project="{escape(project.name)}" data-stalled="{str(stalled).lower()}">'
            f'<td><a href="#project" data-open="project"><b>{escape(project.name)}</b></a>{updated}</td>'
            f'<td>{escape(project.sector)}</td>'
            f'<td data-stage="{escape(project.stage)}"><b>{escape(project.stage)}</b>'
            + render_stage_bar(project.stage_index()) + '</td>'
            f'<td>{escape(project.next_step or "—")}</td>'
            f'<td>{escape(project.held_by or "—")}</td>'
            f'<td class="status">{status}</td></tr>')
    table = (f'<div class="tw"><table class="pipeline-table"><thead><tr>'
             f"<th>Project</th><th>Sector</th><th>Stage</th><th>Next step</th>"
             f"<th>Who holds it</th><th>Status</th>"
             f"</tr></thead><tbody>{''.join(rows)}</tbody></table>")

    declined = declined or []
    declined_rows = "".join(
        f'<li data-declined>{escape(str(d.get("deal", d.get("name", ""))))} — '
        f'{escape(str(d.get("reason", "")))} ({escape(str(d.get("date", "")))})</li>'
        for d in declined)
    declined_tab = (f'<section data-tab="declined"><h2>Declined · {len(declined)}</h2>'
                    f'<p class="mu">Declined projects appear here with the reason and the date '
                    f'of the decision.</p><ul>{declined_rows}</ul></section>')

    return f"""<!doctype html>
<html><head><title>Ihsan — In pipeline</title></head>
<body data-surface="pipeline">
<header><h1>In pipeline</h1>
<p class="mu">Opportunities being screened and checked before a decision.</p>
<a href="#deal-register" data-link="deal-register">deal register</a></header>
<main>{strip}
<p class="mu">In pipeline · {len(projects)} — what needs you comes first.</p>
{table}{declined_tab}
<p class="note">No movement for 14 days turns a project red, and the agent chases whoever
holds it. Every decision is written to the deal register, kept by the Chief of Staff.
Ladhan or Libin is decided deal by deal at the committee stage.</p>
</main>
</body></html>"""


def validate_pipeline_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="pipeline"', "Who holds it", 'data-tab="declined"',
                   'data-link="deal-register"'):
        if needle not in html:
            violations.append(f"pipeline page missing {needle}")
    return violations
