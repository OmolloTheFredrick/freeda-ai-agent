"""The Chief of Staff tasks main page.

Build List §10: amber band with four boxes. Setting up Ihsan is a one-time
card with a progress bar — Restructure and Governance and systems — that
disappears when done; its steps that need the CEO also appear as items. Next
board meeting: date and board-pack progress (the pack shows here, and as an
item only when it needs the CEO). Coming up, each line with an arrow:
compliance, payments waiting for signatories, waiting on others, contracts
ending in 60 days, cash across the companies after the ERP.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from ..design_system import FUNCTIONS
from ...escalation import CRITICAL, IMPORTANT, effective_urgency
from .itemrow import render_item_row, routine_fold_line
from ...scan_cycle import ScanResult

# the one-time card's two groups, contents fixed by the spec
SETUP_RESTRUCTURE = (
    "company names not decided", "articles", "grant agreements with Adeso Kenya",
    "Somali-side changes", "new company set-up stage",
)
SETUP_GOVERNANCE = (
    "investment policy with minimum return", "delegation of authority",
    "bank mandates with two signatories", "accountant for bank payments", "ERP",
    "appointing the independent sharia scholar", "terms of reference for the audit and risk committee",
)


@dataclass
class CoSExtras:
    setup_done: bool = False              # the one-time card disappears when done
    setup_progress: float = 0.0           # 0..1, drives the progress bar
    next_board_meeting: str = ""
    board_pack_progress: str = ""         # e.g. "papers 4 of 9 started"
    compliance: dict = field(default_factory=dict)          # due / actions / overdue
    payments_waiting_signatories: int = 0
    waiting_on_others: int = 0
    contracts_ending_60: int = 0
    cash_note: str = ""                   # after the ERP


def render_cos_tasks(scan: ScanResult, extras: CoSExtras | None = None) -> str:
    extras = extras or CoSExtras()
    items = [i for i in scan.needs_you.all_active() if i.function == "governance"]
    spec = FUNCTIONS["governance"]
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
            f"<h1>Chief of Staff tasks</h1>"
            f"<p>The organisation: governance, compliance, money, people, procurement and systems.</p>"
            f'<a href="#what">What is this?</a><div class="boxes">{boxes}</div></header>')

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
        + '<section data-group="routine" data-state="folded">'
          f'<p>{escape(routine_fold_line(routine))} <button class="show">Show</button></p></section>'
    )

    # the one-time card: progress bar, two groups, disappears entirely when done
    setup = ""
    if not extras.setup_done:
        percent = int(round(extras.setup_progress * 100))
        setup = (
            f'<section data-card="setting-up-ihsan" data-one-time="true">'
            f'<h2>Setting up Ihsan <span class="one-time-label">One-time</span></h2>'
            f'<progress value="{percent}" max="100">{percent}%</progress>'
            f'<div class="setup-group" data-group="restructure"><h3>Restructure</h3><ul>'
            + "".join(f"<li>{escape(s)}</li>" for s in SETUP_RESTRUCTURE)
            + '</ul></div><div class="setup-group" data-group="governance-systems"><h3>Governance and systems</h3><ul>'
            + "".join(f"<li>{escape(s)}</li>" for s in SETUP_GOVERNANCE)
            + "</ul></div></section>"
        )

    board = (
        f'<section data-panel="next-board-meeting"><h2>Next board meeting</h2>'
        f'<p>{escape(extras.next_board_meeting or "not scheduled")}</p>'
        f'<p data-pack-progress>{escape(extras.board_pack_progress)}</p></section>'
    )

    comp = extras.compliance
    coming_lines = [
        f'Compliance ({comp.get("due", 0)} due · {comp.get("actions", 0)} actions · {comp.get("overdue", 0)} overdue)',
        f"{extras.payments_waiting_signatories} payments waiting for signatories",
        f"{extras.waiting_on_others} waiting on others",
        f"{extras.contracts_ending_60} contracts ending in 60 days",
    ]
    if extras.cash_note:
        coming_lines.append(escape(extras.cash_note))
    coming = ('<section data-panel="coming-up"><h2>Coming up</h2><ul>'
              + "".join(f'<li>{escape(line) if line[0].isdigit() else line} <span class="arrow">→</span></li>'
                        for line in coming_lines)
              + "</ul></section>")

    return f"""<!doctype html>
<html><head><title>Ihsan — Chief of Staff tasks</title></head>
<body data-surface="cos-tasks">
{band}
<main>{groups}{setup}{board}{coming}</main>
</body></html>"""


def validate_cos_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ('data-surface="cos-tasks"', "What is this?",
                   'data-panel="next-board-meeting"', 'data-panel="coming-up"',
                   "payments waiting for signatories", "contracts ending in 60 days"):
        if needle not in html:
            violations.append(f"CoS tasks page missing {needle}")
    return violations
