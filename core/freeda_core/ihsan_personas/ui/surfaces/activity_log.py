"""The activity log page — W14.

Build List §17: Agent this week on top (done, sent-after-approval, could-not-
finish with reasons, your corrections, running cost); then everything newest
first grouped by day — time, function colour, kind, what, who approved or
asked. Search box only, no filters. Nothing is ever changed or deleted:
corrections are new lines in the same log.
"""
from __future__ import annotations

from html import escape

# the kinds of entry, fixed by the spec
ENTRY_KINDS = ("Sent", "Filed", "Approved", "Drafted", "Chased", "Changed", "Not done")


def render_entry(entry: dict) -> str:
    kind = entry.get("kind", "")
    if kind not in ENTRY_KINDS:
        raise ValueError(f"'{kind}' is not an activity-log kind")
    return (f'<li class="log-entry" data-kind="{escape(kind)}" '
            f'data-function="{escape(str(entry.get("function", "")))}">'
            f'<span class="time">{escape(str(entry.get("time", "")))}</span> '
            f'<span class="kind">{escape(kind)}</span> '
            f'<span class="what">{escape(str(entry.get("what", "")))}</span>'
            + (f' <span class="who">— {escape(str(entry["who"]))}</span>' if entry.get("who") else "")
            + "</li>")


def render_agent_this_week(summary: dict) -> str:
    corrections = "".join(
        f'<li>{escape(str(c.get("what", "")))} '
        f'<button data-action="approve-rule">Approve rule</button></li>'
        for c in summary.get("corrections", []))
    corrections_block = (f'<div class="corrections"><h4>Your corrections</h4><ul>{corrections}</ul></div>'
                         if corrections else "")
    return (f'<section data-panel="agent-this-week"><h2>Agent this week</h2>'
            f'<p>{summary.get("done", 0)} done · {summary.get("sent", 0)} sent after approval · '
            f'{summary.get("unfinished", 0)} could not finish</p>'
            f"{corrections_block}</section>")


VISIBLE_DAYS = 7   # the log shows a week; earlier days are one click away


def render_activity_log(entries_by_day: dict[str, list], summary: dict | None = None,
                        show_all: bool = False) -> str:
    """``entries_by_day`` maps ISO date -> entries, newest day first. The page
    shows the most recent week; when earlier days exist the control to reach
    them appears — and not when they do not, because a button that would show
    nothing is theatre."""
    ordered = sorted(entries_by_day.keys(), reverse=True)
    truncated = len(ordered) > VISIBLE_DAYS and not show_all
    shown = ordered if show_all else ordered[:VISIBLE_DAYS]
    days = []
    for day in shown:
        rows = "".join(render_entry(e) for e in entries_by_day[day])
        days.append(f'<section class="log-day" data-day="{escape(day)}"><h3>{escape(day)}</h3>'
                    f"<ul>{rows}</ul></section>")
    earlier = ('<p><a class="btn" data-action="show-earlier" href="/activity-log?all=1">'
               "Show earlier days</a></p>" if truncated else "")
    return f"""<!doctype html>
<html><head><title>Ihsan — Activity log</title></head>
<body data-surface="activity-log">
<header><h1>Activity log</h1>
<a class="btn" data-action="export" href="/activity-log/export">Export</a>
<input type="search" placeholder="Search" data-role="search-only"></header>
<main>
{render_agent_this_week(summary or {})}
{"".join(days)}
{earlier}
</main>
</body></html>"""


def export_text(entries_by_day: dict[str, list]) -> str:
    """The export, as plain lines — what the page shows, in a file."""
    lines = []
    for day in sorted(entries_by_day.keys(), reverse=True):
        lines.append(day)
        for e in entries_by_day[day]:
            who = f" — {e['who']}" if e.get("who") else ""
            lines.append(f"  {e.get('time', '')}  {e.get('kind', '')}: {e.get('what', '')}{who}")
    return "\n".join(lines) + "\n"


def validate_activity_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="activity-log"', 'data-panel="agent-this-week"',
                   'data-action="export"'):
        if needle not in html:
            violations.append(f"activity log missing {needle}")
    # search only, no filters
    if 'data-role="filter"' in html or "Filter by" in html:
        violations.append("the activity log has a search box only — no filters")
    return violations
