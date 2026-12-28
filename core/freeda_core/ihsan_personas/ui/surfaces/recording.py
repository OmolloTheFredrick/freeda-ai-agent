"""The recording-meetings surface — the spec's exact words, enforced.

The design (Ihsan_Agent_Recording_Meetings.pdf) is unusually specific, and
every specific is a rule: one big Pause button; while paused nothing is
captured and the minutes say only when it paused; the draft carries
attendees, decisions, actions with owners and dates, and what was not
recorded; nothing is sent until she presses Approve and send — that label,
exactly, because it is the one place the spec permits the word send.
"""
from __future__ import annotations

from html import escape

STATES = ("pick-meeting", "ready", "recording", "paused", "draft")


def render_recording(state: str, *, meeting: dict | None = None,
                     minutes: dict | None = None, elapsed: str = "") -> str:
    if state not in STATES:
        raise ValueError(f"'{state}' is not a recording state — the five are fixed")
    meeting = meeting or {}
    parts = ['<main class="recording-surface">']
    if state == "pick-meeting":
        parts.append("<h1>Record a meeting</h1>")
        parts.append("<p>In-person meetings. For Teams, the agent joins by itself.</p>")
        parts.append('<section class="meeting-picker" data-source="calendar">'
                     "<h2>Which meeting?</h2>")
        # the design's picker: today's meetings as cards, then the unlisted
        # option, then consent — it is a rule, not a nicety, because paused
        # means nothing captured and consent comes before any of it
        for m in minutes.get("pickable_meetings", []):
            parts.append(
                f'<button class="meeting-choice" data-meeting="{escape(str(m.get("title", "")))}">'
                f'<b>{escape(str(m.get("title", "")))}</b>'
                f'<small>{escape(str(m.get("detail", "")))}</small></button>')
        parts.append('<button class="meeting-choice unlisted" data-meeting="">'
                     "<b>A meeting not in my calendar</b>"
                     "<small>You can name it afterwards</small></button>")
        parts.append('<p class="consent-line"><label><input type="checkbox" data-consent="true"> '
                     "<b>Everyone knows it is being recorded</b> — say it at the start; "
                     "the invitation already mentions it.</label></p>")
        parts.append('<button class="start-recording" data-action="start-recording">Start recording</button>')
        parts.append("</section>")
    elif state in ("ready", "recording", "paused"):
        title = escape(str(meeting.get("title", "Meeting")))
        attendees = int(meeting.get("attendees", 0))
        parts.append(f"<h1>{title}</h1>")
        parts.append(f'<p class="attendees">{attendees} attendees</p>')
        if state == "ready":
            parts.append('<p class="consent-line">Confirm everyone knows it is being recorded.</p>')
            parts.append('<button data-action="start-recording">Start recording</button>')
        elif state == "recording":
            parts.append(f'<p class="elapsed">{escape(elapsed)}</p>')
            parts.append('<button class="big-pause" data-action="pause-recording">Pause</button>')
        else:  # paused
            parts.append(f'<p class="elapsed">{escape(elapsed)}</p>')
            parts.append('<p class="paused-truth">Nothing is being recorded</p>')
            parts.append('<button data-action="resume-recording">Resume</button>')
    else:  # draft
        minutes = minutes or {}
        parts.append("<h1>Draft minutes</h1>")
        parts.append('<p class="approval-truth">Nothing is sent until you press Approve and send.</p>')
        attendees = "".join(f"<li>{escape(str(a))}</li>" for a in minutes.get("attendees", []))
        parts.append(f'<section class="attendees"><h2>Attended</h2><ul>{attendees}</ul></section>')
        decisions = "".join(f"<li>{escape(str(d))}</li>" for d in minutes.get("decisions", []))
        parts.append(f'<section class="decisions"><h2>Decisions</h2><ol>{decisions}</ol></section>')
        actions = "".join(
            f'<li>{escape(str(a.get("what", "")))} — {escape(str(a.get("owner", "")))}, '
            f'{escape(str(a.get("due", "")))}</li>' for a in minutes.get("actions", []))
        parts.append(f'<section class="actions"><h2>Actions</h2><ol>{actions}</ol></section>')
        not_recorded = "".join(f"<li>{escape(str(n))}</li>" for n in minutes.get("not recorded", []))
        parts.append(f'<section class="not-recorded"><h2>What was not recorded</h2><ul>{not_recorded}</ul></section>')
        if minutes.get("language flags"):
            flags = "".join(f"<li>{escape(str(f))}</li>" for f in minutes["language flags"])
            parts.append(f'<section class="language-flags"><h2>Check these parts</h2><ul>{flags}</ul></section>')
        parts.append('<button data-action="open-review-panel">Approve and send</button>')
    parts.append("</main>")
    return "\n".join(parts)


def validate_recording_html(html: str, state: str) -> list[str]:
    errors = []
    if state == "recording":
        if html.count("pause-recording") != 1:
            errors.append("exactly one big pause button while recording")
    if state == "paused" and "Nothing is being recorded" not in html:
        errors.append("the paused state must say the truth out loud")
    if state == "draft":
        if "What was not recorded" not in html:
            errors.append("the draft always carries the not-recorded section")
        if 'data-action="send"' in html:
            errors.append("minutes never bypass the approval — the label is Approve and send")
    if 'data-action="delete"' in html:
        errors.append("recordings are never deleted from a button")
    return errors
