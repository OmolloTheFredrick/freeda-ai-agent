"""Meetings, minutes and recording — W4 kernel rules.

Build List §8: recording starts only after "Everyone knows it is being
recorded" is ticked — consent first, always. The paused state means exactly
what it says: nothing is being recorded. Draft minutes within the hour, in
the Ihsan template (attended, decisions, actions), never sent without
approval. Board and committee minutes run on the fixed timeline: the chair
and Kaplan & Stratton check within 7 days; corrections are noted, not
rewrites.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

DRAFT_WITHIN = timedelta(hours=1)
TIMELINE_DAYS = 7  # chair + company secretary check within 7 days


class MinutesError(ValueError):
    pass


@dataclass
class RecordingSession:
    meeting: str
    consent_confirmed: bool = False
    state: str = "not-started"      # not-started | recording | paused | stopped
    decisions_marked: list[str] = field(default_factory=list)
    actions_marked: list[str] = field(default_factory=list)

    def start(self) -> None:
        if not self.consent_confirmed:
            raise MinutesError('recording starts only after "Everyone knows it is being recorded"')
        self.state = "recording"

    def pause(self) -> None:
        if self.state != "recording":
            raise MinutesError("only a recording can pause")
        self.state = "paused"

    def resume(self) -> None:
        if self.state != "paused":
            raise MinutesError("only a paused recording resumes")
        self.state = "recording"

    def stop(self) -> None:
        self.state = "stopped"

    def is_capturing(self) -> bool:
        """The paused state means nothing is being recorded — exactly."""
        return self.state == "recording"


@dataclass
class DraftMinutes:
    meeting: str
    attended: list[str]
    decisions: list[str]
    actions: list[dict]            # owner + what + due
    drafted_at: datetime
    recording_stopped_at: datetime
    approved: bool = False

    def within_the_hour(self) -> bool:
        return self.drafted_at - self.recording_stopped_at <= DRAFT_WITHIN

    def render_template(self) -> str:
        """The Ihsan template — the same shape every time."""
        lines = [f"# Minutes — {self.meeting}", "", "## Attended"]
        lines += [f"- {name}" for name in self.attended]
        lines += ["", "## Decisions"] + [f"- {d}" for d in self.decisions]
        lines += ["", "## Actions"]
        lines += [f"- {a['owner']}: {a['what']}" + (f" (due {a['due']})" if a.get("due") else "")
                  for a in self.actions]
        return "\n".join(lines)


def check_timeline(meeting_date: datetime, checked_by_chair: bool, checked_by_secretary: bool,
                   as_of: datetime) -> list[str]:
    """The board/committee minutes timeline: both checks within 7 days.
    Returns the breaches, empty when on track."""
    breaches = []
    if as_of - meeting_date > timedelta(days=TIMELINE_DAYS):
        if not checked_by_chair:
            breaches.append("the chair has not checked the minutes within 7 days")
        if not checked_by_secretary:
            breaches.append("the company secretary has not checked the minutes within 7 days")
    return breaches

def strike_out_transcript(transcript_lines: list[str], strikethrough_spans: list[tuple[int, int]]) -> list[str]:
    """Transcript strike-out before drafting: lines inside struck spans are
    removed before the minutes are drafted — what was struck never reaches
    the draft."""
    return [line for index, line in enumerate(transcript_lines)
            if not any(start <= index < end for start, end in strikethrough_spans)]


def pause_note(pause_start: str, pause_end: str) -> str:
    """A pause is recorded in the minutes only as timestamps — never with
    what was said, because nothing was recorded."""
    return f"Recording paused {pause_start} to {pause_end}"


def note_taker_line() -> str:
    """W12.6: the meeting note-taker never speaks for the CEO. Its visible
    name says what it is — a note-taker, not a participant with a voice."""
    return "Ihsan Agent (note-taker)"
