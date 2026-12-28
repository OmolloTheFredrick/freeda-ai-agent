"""The Executive Assistant tasks main page.

Build List §11: blue band with What is this?, Updated, and four boxes (All,
Critical, Important, Routine) that filter the page when pressed. Search hint
"Set up a meeting with [name]". One line under the band: press Speak, type in
the search box, or forward anything to ihsan@ihsanfund.org. Critical and
Important items with their source links; Routine folded to one line with a
Show button. Today: a timeline in her current time zone with the other side's
local time. Being drafted with who signs and when ready. Right column kept to
four cards: What you asked for, Inbox, Commitments, Coming up. The page is a
pure function of state.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from ..design_system import FUNCTIONS
from .itemrow import render_item_row, routine_fold_line
from ...escalation import CRITICAL, IMPORTANT, effective_urgency
from ...items import Item
from ...scan_cycle import ScanResult

AGENT_EMAIL = "ihsan@ihsanfund.org"


@dataclass
class EAExtras:
    """State beyond the item list that the EA page renders."""

    timeline: list[dict] = field(default_factory=list)      # today, in her time zone
    being_drafted: list[dict] = field(default_factory=list)  # documents with signer + ready-when
    asked_for: list[dict] = field(default_factory=list)      # what you asked for, with status
    inbox_summary: dict = field(default_factory=dict)        # drafts ready, suspicious held, filed
    commitments: dict = field(default_factory=dict)          # you-owe / waiting-on counts
    coming_up: list[dict] = field(default_factory=list)      # next trip first, then the rest


def _band(function: str, counts: dict[str, int], hint: str) -> str:
    spec = FUNCTIONS[function]
    boxes = " ".join(
        f'<button class="box" data-filter="{name.lower()}">{name} {counts.get(name.lower(), 0)}</button>'
        for name in ("All", "Critical", "Important", "Routine"))
    return (
        f'<header class="band" style="background:{spec["colour"]};color:{spec["text"]}">'
        f'<span class="where">My office (EA)</span><h1>Executive Assistant tasks</h1>'
        f'<p>Your diary, email, meetings, travel and communications.</p>'
        f'<a href="#what">What is this?</a> <span class="updated">Updated just now</span>'
        f'<div class="boxes">{boxes}</div>'
        f'<div class="search" data-hint="{escape(hint)}"></div>'
        f"</header>"
    )


def _grouped_items(items: list[Item], today) -> str:
    critical = [i for i in items if effective_urgency(i, today) == CRITICAL]
    important = [i for i in items if effective_urgency(i, today) == IMPORTANT]
    routine = [i for i in items if effective_urgency(i, today) not in (CRITICAL, IMPORTANT)]

    def rows(group):
        return "".join(render_item_row(i, today) for i in group)

    parts = []
    parts.append(f'<section data-group="critical"><h2>Critical ({len(critical)})<span class="group-rule">Needs you now: real risk to money, the law or a relationship</span></h2>'
                 f"<ul>{rows(critical)}</ul></section>" if critical
                 else '<section data-group="critical" class="empty">Nothing critical today</section>')
    parts.append(f'<section data-group="important"><h2>Important ({len(important)})<span class="group-rule">Needs your decision or approval by its due date</span></h2>'
                 f"<ul>{rows(important)}</ul></section>" if important
                 else '<section data-group="important" class="empty">Nothing important today</section>')
    # Routine is always folded to one line with a Show button
    parts.append(
        f'<section data-group="routine" data-state="folded">'
        f'<p>{escape(routine_fold_line(routine))} <button class="show">Show</button></p></section>')
    return "".join(parts)


def render_ea_tasks(scan: ScanResult, extras: EAExtras | None = None) -> str:
    extras = extras or EAExtras()
    items = [i for i in scan.needs_you.all_active() if i.function == "my-office"]
    counts = {
        "all": len(items),
        "critical": sum(1 for i in items if effective_urgency(i, scan.on) == CRITICAL),
        "important": sum(1 for i in items if effective_urgency(i, scan.on) == IMPORTANT),
        "routine": len(items) - sum(1 for i in items
                                    if effective_urgency(i, scan.on) in (CRITICAL, IMPORTANT)),
    }
    band = _band("my-office", counts, "Set up a meeting with [name]")
    help_line = (f'<p class="help-line">Press Speak, type in the search box, or forward anything '
                 f'to {AGENT_EMAIL} — for example "Set up a meeting with…", "Draft a letter to…", '
                 f'"Log a gift from…".</p>')
    groups = _grouped_items(items, scan.on)

    timeline = "".join(
        f'<li data-time="{escape(str(e.get("time", "")))}">{escape(str(e.get("what", "")))}'
        + (f' <span class="other-zone">{escape(str(e["other_zone"]))}</span>' if e.get("other_zone") else "")
        + "</li>"
        for e in extras.timeline)
    today = f'<section data-panel="today"><h2>Today</h2><ul>{timeline}</ul></section>'

    drafted = "".join(
        f'<li>{escape(str(d.get("what", "")))} — signs: {escape(str(d.get("signer", "no signature")))},'
        f' ready {escape(str(d.get("ready", "")))}</li>'
        for d in extras.being_drafted)
    drafting = f'<section data-panel="being-drafted"><h2>Being drafted</h2><ul>{drafted}</ul></section>'

    def card(name, inner):
        return f'<div class="card" data-card="{name}"><h3>{escape(name.replace("-", " ").title())}</h3>{inner}</div>'

    right = "".join([
        card("what-you-asked-for", "".join(f"<li>{escape(str(a.get('what', '')))}: {escape(str(a.get('status', '')))}</li>"
                                           for a in extras.asked_for)),
        card("inbox", f'<p>{extras.inbox_summary.get("drafts-ready", 0)} drafts ready, '
                      f'{extras.inbox_summary.get("suspicious", 0)} suspicious held</p>'),
        card("commitments", f'<p>you owe others {extras.commitments.get("you-owe", 0)}, '
                            f'waiting on others {extras.commitments.get("waiting", 0)}</p>'),
        card("coming-up", "".join(f"<li>{escape(str(c.get('what', '')))}</li>" for c in extras.coming_up)),
    ])
    right_column = f'<aside class="right-column" data-cards="4">{right}</aside>'

    return f"""<!doctype html>
<html><head><title>Ihsan — Executive Assistant tasks</title></head>
<body data-surface="ea-tasks">
{band}
<main>
{help_line}
{groups}
{today}
{drafting}
{right_column}
</main>
</body></html>"""


def validate_ea_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="ea-tasks"', "What is this?", 'data-filter="all"',
                   'data-filter="critical"', 'data-filter="important"', 'data-filter="routine"',
                   'data-group="routine" data-state="folded"', AGENT_EMAIL,
                   'data-panel="today"', 'data-panel="being-drafted"'):
        if needle not in html:
            violations.append(f"EA tasks page missing {needle}")
    # the right column is kept to four cards so the page stays short
    if html.count('class="card" data-card=') != 4:
        violations.append("the right column is exactly four cards")
    return violations
