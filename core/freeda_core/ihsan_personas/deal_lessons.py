"""Terminated deals feed screening — structurally, not by reminder.

The IA design's Terminated page carries a Lessons column against every
ended deal, and the spec says the lessons learned feed back into screening.
A lesson that lives in a note nobody reads is not a control. The structural
version: a screening note is incomplete — it cannot be marked complete —
until the lessons of terminated deals in the same sector have been reviewed
and either applied or consciously set aside with a reason.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class LessonError(ValueError):
    pass


@dataclass
class TerminatedDeal:
    project: str
    sector: str
    how_it_ended: str               # sold | completed | exited | closed
    lessons: str = ""               # the lessons-learned note, in the deal register


@dataclass
class ScreeningReview:
    """The screening note's relationship with the lessons of the dead."""
    deal_id: str
    sector: str
    lessons_reviewed: list = field(default_factory=list)   # project names
    set_aside: dict = field(default_factory=dict)          # project -> reason

    def completeness_check(self, terminated: list[TerminatedDeal]) -> dict:
        """The screening is incomplete while a same-sector lesson is neither
        reviewed nor set aside with a reason. The gaps are the answer."""
        relevant = [d for d in terminated if d.sector == self.sector and d.lessons]
        missing = [d.project for d in relevant
                   if d.project not in self.lessons_reviewed and d.project not in self.set_aside]
        return {"complete": not missing, "missing": missing,
                "note": "the lessons of the dead are read before the living are screened"
                if missing else "every relevant lesson reviewed or consciously set aside"}

    def review(self, project: str) -> None:
        if project not in self.lessons_reviewed:
            self.lessons_reviewed.append(project)

    def set_aside_with_reason(self, project: str, reason: str) -> None:
        if not reason.strip():
            raise LessonError("setting a lesson aside needs a reason — silence is not review")
        self.set_aside[project] = reason
