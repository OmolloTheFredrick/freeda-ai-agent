"""The calendar page.

Build List §11 (line 354): this week — the next 7 days from today, by day,
coloured by function, protected time dashed, holidays marked — with Next
week at a glance (busiest day, travel, deadlines, what to prepare; updated
every Monday at 9:00). Anyone else who checks her calendar sees only Busy;
meetings on sensitive matters (the board, HR, partner negotiations, Somali
politics) are private automatically. Each meeting shows the other side's
local time. Meeting times to approve: what needs her, with Approve all,
and what the agent handled.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from html import escape

from ..design_system import FUNCTIONS

# sensitive matters are private automatically — the list is fixed by the spec
SENSITIVE_MATTER_KINDS = frozenset({"board", "hr", "partner-negotiations", "somali-politics"})
WEEK_DAYS = 7


@dataclass
class Meeting:
    title: str
    day: date
    time: str
    function: str            # investments | governance | my-office — drives the colour
    other_side_time: str = ""   # the other side's local time, when different
    kind: str = ""              # a sensitive-matter kind, if any
    protected: bool = False

    def is_private(self) -> bool:
        return self.kind in SENSITIVE_MATTER_KINDS


@dataclass
class MeetingTimeRequest:
    """A meeting time waiting for the CEO — part of the Approve-all batch."""
    what: str
    needs_ceo: bool = True        # False = the agent handled it (holding reply, internal move…)
    how_handled: str = ""


def visible_title(meeting: Meeting, viewer_is_ceo: bool) -> str:
    """Anyone but the CEO sees only Busy; sensitive matters are private even in hers."""
    if not viewer_is_ceo:
        return "Busy"
    if meeting.is_private():
        return "Private"
    return meeting.title


def render_week(meetings: list[Meeting], today: date, viewer_is_ceo: bool = True) -> str:
    days = []
    for offset in range(WEEK_DAYS):
        day = today + timedelta(days=offset)
        day_meetings = [m for m in meetings if m.day == day]
        entries = "".join(
            f'<li class="meeting" data-function="{escape(m.function)}"'
            + (' data-private="true"' if viewer_is_ceo and m.is_private() else "")
            + f' style="border-left-color:{FUNCTIONS.get(m.function, {}).get("colour", "#888")}">'
            + f'{escape(m.time)} {escape(visible_title(m, viewer_is_ceo))}'
            + (f' <span class="other-side-time">{escape(m.other_side_time)}</span>' if m.other_side_time and viewer_is_ceo else "")
            + ("</li>")
            for m in sorted(day_meetings, key=lambda m: m.time))
        protected = ' data-has-protected="true"' if any(m.protected for m in day_meetings) else ""
        days.append(f'<section class="day" data-day="{day.isoformat()}"{protected}>'
                    f'<h3>{day.strftime("%A %d %b")}</h3><ul>{entries}</ul></section>')
    return f'<div class="week" data-days="7">{"".join(days)}</div>'


def render_meeting_times(requests: list[MeetingTimeRequest]) -> str:
    waiting = [r for r in requests if r.needs_ceo]
    handled = [r for r in requests if not r.needs_ceo]
    waiting_rows = "".join(f'<li data-needs-ceo="true">{escape(r.what)}</li>' for r in waiting)
    handled_rows = "".join(
        f'<li data-handled="true">{escape(r.what)} — {escape(r.how_handled)}</li>' for r in handled)
    approve_all = ('<button data-action="open-review-panel">Approve all</button>' if waiting else "")
    return (f'<section data-panel="meeting-times"><h2>Meeting times to approve</h2>'
            f"{approve_all}"
            f'<ul class="waiting">{waiting_rows}</ul>'
            f'<h3>Handled by the agent</h3><ul class="handled">{handled_rows}</ul></section>')


def render_calendar(meetings: list[Meeting], today: date, requests: list[MeetingTimeRequest],
                    next_week_glance: dict | None = None, viewer_is_ceo: bool = True) -> str:
    glance = ""
    if next_week_glance:
        glance = ('<section data-panel="next-week"><h2>Next week at a glance</h2>'
                  f'<p>busiest day: {escape(str(next_week_glance.get("busiest-day", "—")))}</p>'
                  f'<p>{escape(str(next_week_glance.get("note", "")))}</p></section>')
    return f"""<!doctype html>
<html><head><title>Ihsan — Calendar</title></head>
<body data-surface="calendar">
<header><h1>Calendar</h1></header>
<main>
{render_week(meetings, today, viewer_is_ceo)}
{glance}
{render_meeting_times(requests) if viewer_is_ceo else ""}
</main>
</body></html>"""


def validate_calendar_html(html: str, viewer_is_ceo: bool = True) -> list[str]:
    violations: list[str] = []
    if 'data-surface="calendar"' not in html:
        violations.append("not the calendar page")
    if html.count('class="day"') != WEEK_DAYS:
        violations.append("the week is exactly 7 days from today")
    if not viewer_is_ceo and "Meeting times to approve" in html:
        violations.append("meeting approvals are the CEO's — nobody else ever sees them")
    return violations
