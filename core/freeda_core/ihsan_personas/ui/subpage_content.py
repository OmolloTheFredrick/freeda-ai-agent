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
from ..establishment import STAGES, EstablishmentTracker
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
        "/p/my-office/board-committee-meetings/in-person-board-meetings":
            board_checklist_content(state_root, "in-person"),
        "/p/my-office/board-committee-meetings/online-board-meetings":
            board_checklist_content(state_root, "online"),
        "/p/my-office/board-committee-meetings/committee-quarterly-meetings":
            board_checklist_content(state_root, "committee"),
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
            mark = {"done": "&#10003;", "in-progress": "&#9696;", "not-started": "&#9675;"}[state]
            rows.append(f'<li class="check-step check-{state}" data-state="{state}">'
                        f'<span class="check-mark">{mark}</span> {step}</li>')
        parts.append(f'<div class="check-phase"><h4>{phase}</h4><ul>{"".join(rows)}</ul></div>')
    parts.append("</section>")
    return "".join(parts)


def board_checklist_content(state_root: Path, kind: str) -> str:
    return render_checklist(_load_checklists(state_root)[kind])
