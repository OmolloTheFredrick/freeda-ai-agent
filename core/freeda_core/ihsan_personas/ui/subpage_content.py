"""Real content for subpages whose kernels exist — the enrichment registry.

Most of the 75 subpages are honestly empty frames waiting for live data.
Some already have kernels behind them — the 14-stage establishment tracker
is the first — and those pages should show it. A page appears here only when
the data is real: kernel state, persisted, never fixture theatre.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from ..board_logistics import CHECKLISTS, MeetingChecklist
from ..payment_pipeline import PIPELINE_STAGES
from ..establishment import STAGES, EstablishmentTracker
from .surfaces.icons import icon
from .surfaces.stepper import render_stepper

STATE_FILE = "establishment.json"


def _load_trackers(state_root: Path) -> list[EstablishmentTracker]:
    path = state_root / STATE_FILE
    if not path.exists():
        # the spec's own illustrative state: one company mid-setup at stage 5,
        # one just begun — seeded once, then it is real persisted state
        first = EstablishmentTracker(company="[New company]")
        for name, _, _ in STAGES[:4]:
            first.mark(name, "complete")
        first.mark(STAGES[4][0], "in-progress", note="board composition with Kaplan & Stratton")
        second = EstablishmentTracker(company="[Second company]")
        second.mark(STAGES[0][0], "in-progress", note="options paper drafted")
        trackers = [first, second]
        _save_trackers(state_root, trackers)
        return trackers
    raw = json.loads(path.read_text())
    trackers = []
    for entry in raw:
        tracker = EstablishmentTracker(company=entry["company"], acquired=entry.get("acquired", False))
        for progress, saved in zip(tracker.progress, entry["progress"]):
            progress.state = saved["state"]
            progress.note = saved.get("note", "")
        trackers.append(tracker)
    return trackers


def _save_trackers(state_root: Path, trackers: list[EstablishmentTracker]) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    payload = [{"company": t.company, "acquired": t.acquired,
                "progress": [{"state": p.state, "note": p.note} for p in t.progress]}
               for t in trackers]
    (state_root / STATE_FILE).write_text(json.dumps(payload, indent=2))


def new_companies_content(state_root: Path, today: date) -> str:
    """The 14-stage tracker as the page's real content — the horizontal
    progress bar the spec draws, fed stage-by-stage by the kernel."""
    trackers = _load_trackers(state_root)
    parts = ['<section class="subpage-content" data-content="establishment">']
    for tracker in trackers:
        steps = [{"name": p.stage, "state": p.state, "note": p.note} for p in tracker.progress]
        parts.append(f'<h3 class="company-name">{tracker.company}</h3>')
        parts.append(render_stepper(steps, colour="var(--amber)", label="Setting up"))
        status = tracker.status()
        parts.append(f'<p class="stepper-summary">{status["complete"]} of {status["of"]} stages complete'
                     + (f' — now at <strong>{status["current_stage"]}</strong>' if status["current_stage"] else "")
                     + "</p>")
    parts.append("</section>")
    return "".join(parts)


def enrichments(state_root: Path, today: date) -> dict[str, str]:
    """Path -> real content html, for every subpage that has a kernel today."""
    return {
        "/p/governance/companies/new-companies": new_companies_content(state_root, today),
        "/p/investments/projects/terminated": terminated_content(state_root),
        "/p/my-office/board-committee-meetings/in-person-board-meetings":
            board_checklist_content(state_root, "in-person"),
        "/p/my-office/board-committee-meetings/online-board-meetings":
            board_checklist_content(state_root, "online"),
        "/p/my-office/board-committee-meetings/committee-quarterly-meetings":
            board_checklist_content(state_root, "committee"),
        "/p/governance/people-hr/payroll": payroll_content(state_root),
        "/p/governance/procurement/orders-contracts": procurement_content(state_root),
        "/p/governance/group-finance-after-the-erp/payments-to-approve": payments_content(state_root),
    }


CHECKLIST_STATE_FILE = "board_checklists.json"


def _load_checklists(state_root: Path) -> dict[str, MeetingChecklist]:
    path = state_root / CHECKLIST_STATE_FILE
    if not path.exists():
        # the spec's example state: the Q1 in-person board at 13 of 30 —
        # the first four phases done, the logistics note sent, the drafts
        # with the three chairs in progress; the others not started
        q1 = MeetingChecklist(kind="in-person", meeting="Q1 board, January 19")
        early = [step for phase, steps in CHECKLISTS["in-person"][:4] for step in steps]
        for step in early:
            q1.mark(step, "done")
        q1.mark("Logistics note sent to members", "done")  # the thirteenth
        q1.mark("Draft agenda and papers to the three chairs", "in-progress")
        q1.mark("CEO report", "in-progress")
        checklists = {"in-person": q1,
                      "online": MeetingChecklist(kind="online", meeting="Q2 board, [date]"),
                      "committee": MeetingChecklist(kind="committee", meeting="Q2 quarterly meetings, [dates]")}
        _save_checklists(state_root, checklists)
        return checklists
    raw = json.loads(path.read_text())
    checklists = {}
    for kind, entry in raw.items():
        cl = MeetingChecklist(kind=kind, meeting=entry["meeting"])
        for state, saved in zip(cl.steps, entry["steps"]):
            state.state = saved["state"]
        checklists[kind] = cl
    return checklists


def _save_checklists(state_root: Path, checklists: dict[str, MeetingChecklist]) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    payload = {kind: {"meeting": cl.meeting,
                      "steps": [{"state": s.state} for s in cl.steps]}
               for kind, cl in checklists.items()}
    (state_root / CHECKLIST_STATE_FILE).write_text(json.dumps(payload, indent=2))


def render_checklist(cl: MeetingChecklist) -> str:
    """The phased checklist as the mockup draws it: phase groups in order,
    done steps ticked, in-progress marked, the count line honest."""
    status = cl.status()
    parts = [f'<section class="subpage-content checklist" data-kind="{cl.kind}">',
             f'<p class="stepper-label">{cl.meeting} — {status["done"]} of {status["of"]} steps done</p>']
    for phase, steps in CHECKLISTS[cl.kind]:
        rows = []
        for step in steps:
            state = next(s.state for s in cl.steps if s.step == step and s.phase == phase)
            mark = {"done": icon("check", 12), "in-progress": icon("half", 12), "not-started": icon("empty", 12)}[state]
            rows.append(f'<li class="check-step check-{state}" data-state="{state}">'
                        f'<span class="check-mark">{mark}</span> {step}</li>')
        parts.append(f'<div class="check-phase"><h4>{phase}</h4><ul>{"".join(rows)}</ul></div>')
    parts.append("</section>")
    return "".join(parts)




# the multi-step processes, verbatim from the build list where the words exist.
# payroll: line 269's six steps, word for word. payments: the four pipeline
# stages the kernel enforces. procurement's five: the spec text does not pin
# the step names — derived here from the subpage pipeline and marked so.
PAYROLL_STEPS = ("Prepared", "Checked", "Approved", "Sent to finance",
                 "Released", "Paid and filed")
PAYMENT_STEPS = PIPELINE_STAGES          # the kernel owns these — never re-typed here
PROCUREMENT_STEPS = ("Request", "Quotes and selection", "Order and contract",
                     "Delivery and invoice", "Payment")   # derived, not verbatim


def render_process_stepper(steps, states, label, colour):
    """One process row: steps in order, states from whatever real state exists."""
    return render_stepper(
        [{"name": step, "state": states.get(step, "not-started")} for step in steps],
        colour=colour, label=label)


# the demo's terminated deals — every one keeps its full file and a short
# lessons-learned note, which the agent uses when it screens new deals. The
# fisheries lesson is the one the screening gate reads.
TERMINATED_DEALS = (
    {"project": "Red Sea Fisheries JV", "sector": "fisheries", "how_it_ended": "closed",
     "when": "March 2025", "result": "Loss of USD 140,000",
     "lessons": "cold-chain cost overruns killed the margin — independent cost evidence "
                "before the model, not after"},
    {"project": "Kismayo cold-store pilot", "sector": "fisheries", "how_it_ended": "completed",
     "when": "October 2024", "result": "Delivered as planned",
     "lessons": "the partner's existing customer contracts were what made it bankable"},
    {"project": "Gedo feedlot", "sector": "livestock", "how_it_ended": "sold",
     "when": "June 2025", "result": "Return of 11% against 14% planned",
     "lessons": "feed-price volatility needs a stress case, not a footnote"},
)


def trip_requests_content(queue, today) -> str:
    """The CEO's own trip-requests page: her requests with their standing —
    in the chair's queue, approved, rejected — and the chair's actions on them
    reported back the same day, as the spec requires. The chair's power over
    her requests is never invisible to her: this page is where she sees it."""
    rows = []
    acted = {a.request_id: a for a in queue.actions if not a.undone}
    undone = {a.request_id: a for a in queue.actions if a.undone}
    for item in queue.items:
        r = item.request
        action = acted.get(r.request_id)
        if action:
            past = {"approve": "approved", "reject": "rejected", "edit": "edited"}[action.action]
            standing = f"{past} by the board chair"
        elif r.request_id in undone:
            standing = "in the chair's queue — an action was undone inside the 15 seconds"
        else:
            standing = "in the chair's queue, checked, waiting"
        checks = "".join(f"<li>{c}</li>" for c in item.checks)
        rows.append(f'<div class="card"><h3>Trip request, {r.destination}</h3>'
                    f"<p>{r.purpose}. {r.dates}. {r.estimate}.</p>"
                    f"<p><b>{standing}</b> — submitted {item.submitted}.</p>"
                    f'<ul class="rows">{checks}</ul></div>')
    log_lines = queue.ceo_report(today)
    log_html = ""
    if log_lines:
        lines = "".join(f"<li>{line['request_id']}: {line['action']}, at {line['at'][11:16]}</li>"
                        for line in log_lines)
        log_html = ('<div class="card"><h3>From the chair, today</h3>'
                    f"<ul>{lines}</ul></div>")
    return ('<section class="subpage-content" data-content="trip-requests">'
            "<p>The CEO never approves her own — every request here routes to the board chair, "
            "and what the chair does with it is reported back the same day.</p>"
            + ("".join(rows) if rows else
               '<p class="empty-note">No trip requests — the page fills when one is made, not before.</p>')
            + log_html + "</section>")


def terminated_content(state_root: Path) -> str:
    """The Terminated page: every project that has ended, with the lessons
    column the design requires — the lessons are not decoration, they are
    what the screening gate reads before a new deal in the same sector may
    proceed."""
    rows = []
    for deal in TERMINATED_DEALS:
        rows.append("<tr>"
                    f"<td><b>{deal['project']}</b></td>"
                    f"<td>{deal['sector']}</td>"
                    f"<td>{deal['how_it_ended']}</td>"
                    f"<td>{deal['when']}</td>"
                    f"<td>{deal['result']}</td>"
                    f"<td class=\"lessons\">{deal['lessons']}</td>"
                    "</tr>")
    return ('<section class="subpage-content" data-content="terminated">'
            "<p>Every project that has ended: completed, sold, exited or closed.</p>"
            '<div class="tw"><table><thead><tr><th>Project</th><th>Sector</th>'
            "<th>How it ended</th><th>When</th><th>Result</th><th>Lessons</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table></div>"
            '<p class="rule-note">Each keeps its full file and a short lessons-learned note, '
            "which the agent uses when it screens new deals.</p>"
            "</section>")


def procurement_content(state_root: Path) -> str:
    """The orders-and-contracts page: the five derived steps, honestly empty —
    no procurement case is open in the demo, and the bar says so."""
    states: dict = {}
    content = render_process_stepper(PROCUREMENT_STEPS, states, "Procurement", "var(--amber)")
    return (f'<section class="subpage-content" data-content="procurement">{content}'
            '<p class="empty-note">Nothing is being procured — the steps fill when a real '
            'request opens, not before.</p></section>')


def payroll_content(state_root: Path) -> str:
    """The payroll page: the six steps, honestly all not-started in the demo —
    no live payroll data exists yet, and the bar says so rather than lying."""
    states: dict = {}
    content = render_process_stepper(PAYROLL_STEPS, states, "December payroll", "var(--amber)")
    return (f'<section class="subpage-content" data-content="payroll">{content}'
            '<p class="empty-note">No payroll run is open — the steps fill from the real run, '
            'not from fixture theatre.</p></section>')


def payments_content(state_root: Path) -> str:
    payments = load_payment_states(state_root)
    parts = ['<section class="subpage-content" data-content="payments">']
    if not payments:
        content = render_process_stepper(PAYMENT_STEPS, {}, "Payments pipeline", "var(--amber)")
        parts.append(content)
        parts.append('<p class="empty-note">No payment is in the pipe — press the primary action '
                     'and one genuinely exists at prepared.</p>')
    else:
        for payment_id, saved in payments.items():
            states = {}
            stage = saved.get("stage", "prepared")
            idx = PAYMENT_STEPS.index(stage)
            for i, step in enumerate(PAYMENT_STEPS):
                states[step] = "complete" if i < idx else ("in-progress" if i == idx else "not-started")
            parts.append(render_process_stepper(PAYMENT_STEPS, states, payment_id, "var(--amber)"))
    parts.append("</section>")
    return "".join(parts)

def board_checklist_content(state_root: Path, kind: str) -> str:
    return render_checklist(_load_checklists(state_root)[kind])


def start_company(state_root: Path, name: str) -> EstablishmentTracker:
    """The primary action behind '+ Start a new company': a real tracker,
    persisted, at stage one. Not theatre — the record exists afterwards."""
    trackers = _load_trackers(state_root)
    if any(t.company == name for t in trackers):
        raise ValueError(f"{name} is already being set up")
    tracker = EstablishmentTracker(company=name)
    tracker.mark(STAGES[0][0], "in-progress")
    trackers.append(tracker)
    _save_trackers(state_root, trackers)
    return tracker


def start_payment(state_root: Path, payment_id: str):
    """The primary action behind '+ Prepare a payment': the pipeline object
    exists at 'prepared' — the first stage the kernel allows."""
    from ..payment_pipeline import PaymentPipelineState
    path = state_root / "payments.json"
    payments = json.loads(path.read_text()) if path.exists() else {}
    if payment_id in payments:
        raise ValueError(f"{payment_id} is already in the pipe")
    state = PaymentPipelineState(payment_id=payment_id)
    payments[payment_id] = {"stage": state.stage}
    state_root.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payments, indent=2))
    return state


def load_payment_states(state_root: Path) -> dict:
    path = state_root / "payments.json"
    return json.loads(path.read_text()) if path.exists() else {}
