"""The horizontal progress bar — one component for every multi-step process.

The spec draws the same pattern four times: the 14-stage company setup, the
6-step payroll, the 5-step procurement, the 4-step payments. One renderer,
fed by whatever kernel owns the process: done steps are green, the current
step is the function colour, the rest are grey. The steps never lie — the
component takes exactly the states the kernel reports and renders nothing
it invents.
"""
from __future__ import annotations

from html import escape

from .icons import icon


def render_stepper(steps: list[dict], *, colour: str = "var(--amber)",
                   label: str = "") -> str:
    """steps: [{"name": ..., "state": "complete"|"in-progress"|"not-started"}]
    in order. The count line — 5 of 14 — is the honest summary."""
    total = len(steps)
    done = sum(1 for s in steps if s.get("state") == "complete")
    parts = [f'<div class="stepper" data-steps="{total}" data-done="{done}">']
    if label:
        parts.append(f'<p class="stepper-label">{escape(label)} — {done} of {total}</p>')
    parts.append('<ol class="stepper-track">')
    for index, step in enumerate(steps, start=1):
        state = step.get("state", "not-started")
        cls = {"complete": "step-done", "in-progress": "step-current"}.get(state, "step-todo")
        marker = icon("check", 12) if state == "complete" else str(index)
        note = step.get("note", "")
        note_html = f'<span class="step-note">{escape(note)}</span>' if note else ""
        parts.append(
            f'<li class="stepper-step {cls}" data-state="{escape(state)}"'
            f' style="--step-accent:{colour}">'
            f'<span class="step-marker">{marker}</span>'
            f'<span class="step-name">{escape(str(step.get("name", "")))}</span>'
            f'{note_html}</li>')
    parts.append("</ol></div>")
    return "".join(parts)
