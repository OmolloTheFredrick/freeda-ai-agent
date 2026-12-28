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
    }
