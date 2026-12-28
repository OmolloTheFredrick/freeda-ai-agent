"""Meeting setup by voice or text — W7.2, EA-15 on the voice-loop kernel.

Build List §11 and EA §2: read back the full name before acting; the CEO
approves every meeting request herself, permanently, until she changes it in
Settings. Nothing is ever scheduled or replied to directly: a confirmed voice
note produces a meeting-time draft that waits in Meeting times to approve.
Unconfirmed names block acting entirely — the voice loop's rule, not this
module's choice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .voice_loop import Glossary, HeardName, VoiceLoop, VoiceRequest


class MeetingSetupError(ValueError):
    pass


@dataclass
class MeetingRequest:
    """What the CEO asked for, once her voice note is confirmed."""
    who: list[str]                # confirmed full names
    when: str = ""
    where_or_how: str = ""
    purpose: str = ""
    transcript: str = ""          # the corrected transcript, downstream-safe


@dataclass
class MeetingSetupResult:
    state: str                    # needs-confirmation | awaiting-ceo-approval
    voice_request: VoiceRequest
    draft: dict[str, Any] | None = None
    detail: str = ""


class MeetingSetup:
    """Drives one meeting request from voice note to CEO-approval-ready draft."""

    def __init__(self, loop: VoiceLoop | None = None) -> None:
        self.loop = loop or VoiceLoop(Glossary())

    def intake(self, request_id: str, transcript: str, names: list[HeardName],
               *, when: str = "", purpose: str = "") -> MeetingSetupResult:
        """A voice or text note arrives. If any name is unconfirmed — and they
        all are, at intake — the only next step is the repeat-back."""
        request = self.loop.intake(request_id, transcript, names)
        if not self.loop.actionable(request):
            return MeetingSetupResult(state="needs-confirmation", voice_request=request,
                                    detail="confirm or correct before anything is drafted")
        return self._draft(request, when=when, purpose=purpose)

    def confirmed(self, request: VoiceRequest, *, when: str = "", purpose: str = "") -> MeetingSetupResult:
        """The CEO confirmed the repeat-back. Now the draft may be built — and
        even then it waits for her approval like every other meeting time."""
        self.loop.confirm(request)
        if not self.loop.actionable(request):
            raise MeetingSetupError("unconfirmed names still block acting — no override exists")
        return self._draft(request, when=when, purpose=purpose)

    def _draft(self, request: VoiceRequest, *, when: str, purpose: str) -> MeetingSetupResult:
        corrected = self.loop.apply_corrections(request)
        who = [self.loop.glossary.correct(n.as_heard) for n in request.names]
        draft = {
            "type": "meeting-time",
            "who": who,
            "when": when,
            "purpose": purpose,
            "from_transcript": corrected,
            # the permanent rule: she approves every meeting request, and that
            # ends only in Settings — never by habit, never by repetition
            "needs_ceo_approval": True,
            "source": "voice" if request.transcript else "text",
        }
        return MeetingSetupResult(state="awaiting-ceo-approval", voice_request=request,
                                  draft=draft, detail="draft waiting in Meeting times to approve")
