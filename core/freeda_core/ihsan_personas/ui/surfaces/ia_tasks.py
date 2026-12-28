"""The Investment Analyst tasks main page.

Build List §9: green band with four boxes (All, Critical, Important, Routine);
one line: "Deals, projects, performance and capital raising." The right
column carries the memo route as six dots in one row — "Step 3 of 6: Adeso
CFO review", See all steps — plus approved deals in their first 100 days with
"On watch list: [N]" linking to Business performance, and the Capital raising
card. The memo route itself is fixed by the approval-routes table: sharia
review, CEO, Adeso CFO review, investment committee chair, investment
committee (a deal meeting, or the next quarterly meeting) — with the board
and Adeso Kenya consent as conditional steps, never numbered in the six.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from ..design_system import FUNCTIONS
from ...escalation import CRITICAL, IMPORTANT, effective_urgency
from .itemrow import render_item_row, routine_fold_line
from ...items import Item
from ...scan_cycle import ScanResult

# the memo route display names, in order — the six dots. Conditional steps
# (board above committee limits, Adeso Kenya consent on reserved matters) are
# not dots: they apply only when their condition holds.
MEMO_ROUTE_STEPS = (
    "sharia review",
    "CEO",
    "Adeso CFO review",
    "investment committee chair",
    "investment committee",
    "board sign-off",
)
COMMITTEE_STEP_LABEL = "deal meeting, or the next quarterly meeting"


@dataclass
class IAExtras:
    memo_step: int = 0                       # current route position, 0 = not started
    memo_total: int = 6
    first_100_days: list[dict] = field(default_factory=list)  # approved deals in their first 100 days
    watch_list_count: int = 0
    capital_raising: dict = field(default_factory=dict)       # next pledge, proposals out, not received


def render_route_dots(current_step: int, total: int = 6) -> str:
    """The memo route as six dots in one row, current position labelled."""
    dots = []
    for position in range(1, total + 1):
        state = "done" if position < current_step else ("current" if position == current_step else "todo")
        label = MEMO_ROUTE_STEPS[position - 1] if position <= len(MEMO_ROUTE_STEPS) else ""
        dots.append(f'<span class="dot" data-step="{position}" data-state="{state}" '
                    f'title="{escape(label)}"></span>')
    label = MEMO_ROUTE_STEPS[current_step - 1] if 0 < current_step <= len(MEMO_ROUTE_STEPS) else "not started"
    return (f'<div class="route-dots" data-total="{total}">'
            + "".join(dots)
            + f'<p>Step {current_step} of {total}: {escape(label)} '
              f'<a href="#steps">See all steps</a></p></div>')


def render_ia_tasks(scan: ScanResult, extras: IAExtras | None = None) -> str:
    extras = extras or IAExtras()
    items = [i for i in scan.needs_you.all_active() if i.function == "investments"]
    spec = FUNCTIONS["investments"]
    counts = {
        "all": len(items),
        "critical": sum(1 for i in items if effective_urgency(i, scan.on) == CRITICAL),
        "important": sum(1 for i in items if effective_urgency(i, scan.on) == IMPORTANT),
    }
    counts["routine"] = counts["all"] - counts["critical"] - counts["important"]
    boxes = " ".join(
        f'<button class="box" data-filter="{n.lower()}">{n} {counts[n.lower()]}</button>'
        for n in ("All", "Critical", "Important", "Routine"))
    band = (f'<header class="band" style="background:{spec["colour"]};color:{spec["text"]}">'
            f"<h1>Investment Analyst tasks</h1>"
            f"<p>Deals, projects, performance and capital raising.</p>"
            f'<a href="#what">What is this?</a>'
            f'<div class="boxes">{boxes}</div></header>')

    critical = [i for i in items if effective_urgency(i, scan.on) == CRITICAL]
    important = [i for i in items if effective_urgency(i, scan.on) == IMPORTANT]
    routine = [i for i in items if effective_urgency(i, scan.on) not in (CRITICAL, IMPORTANT)]

    def rows(group):
        return "".join(render_item_row(i, scan.on) for i in group)

    groups = (
        (f'<section data-group="critical"><h2>Critical ({len(critical)})<span class="group-rule">Needs you now: real risk to money, the law or a relationship</span></h2><ul>{rows(critical)}</ul></section>'
         if critical else '<section data-group="critical" class="empty">Nothing critical today</section>')
        + (f'<section data-group="important"><h2>Important ({len(important)})<span class="group-rule">Needs your decision or approval by its due date</span></h2><ul>{rows(important)}</ul></section>'
           if important else '<section data-group="important" class="empty">Nothing important today</section>')
        + (f'<section data-group="routine" data-state="folded">'
           f'<p>{escape(routine_fold_line(routine))} <button class="show">Show</button></p>'
           f'<ul class="routine-rows">{rows(routine)}</ul></section>')
    )

    hundred = "".join(
        f'<li>{escape(str(d.get("deal", "")))} — day {escape(str(d.get("day", "")))}</li>'
        for d in extras.first_100_days)
    watch = (f'<p><a href="#business-performance" data-link="business-performance">'
             f'On watch list: {extras.watch_list_count}</a></p>')
    cr = extras.capital_raising
    capital = (f'<div class="card" data-card="capital-raising"><h3>Capital raising</h3>'
               f'<p>next pledge payment {escape(str(cr.get("next-pledge", "—")))}</p>'
               f'<p>{cr.get("proposals-out", 0)} proposals out</p>'
               f'<p>{cr.get("pledges-not-received", 0)} pledges not yet received</p></div>')

    right = (f'<aside class="right-column">'
             f'<div class="card" data-card="memo-route">{render_route_dots(extras.memo_step, extras.memo_total)}'
             f'<p class="committee-note">{escape(COMMITTEE_STEP_LABEL)}</p></div>'
             f'<div class="card" data-card="first-100"><h3>First 100 days</h3><ul>{hundred}</ul>{watch}</div>'
             f"{capital}</aside>")

    return f"""<!doctype html>
<html><head><title>Ihsan — Investment Analyst tasks</title></head>
<body data-surface="ia-tasks">
{band}
<main>{groups}{right}</main>
</body></html>"""


def validate_ia_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="ia-tasks"', "Deals, projects, performance and capital raising.",
                   'data-card="memo-route"', 'data-card="capital-raising"',
                   "See all steps", 'data-link="business-performance"'):
        if needle not in html:
            violations.append(f"IA tasks page missing {needle}")
    if html.count('class="dot"') != 6:
        violations.append("the memo route is exactly six dots")
    return violations
