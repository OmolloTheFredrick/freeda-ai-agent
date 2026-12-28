"""The voice confirmation loop — repeat back before acting.

EA Skill 2 and Skill 15 share one rule: dictation mishears names, so the agent
repeats back names and organisations — in the full form, with the organisation
— and waits for the CEO to confirm or correct before acting on them. Nothing
is acted on while a name is unconfirmed. Corrections are not just fixes for
this one task: they go into the glossary so the same name is never misheard
the same way twice, and the glossary is editable without code.

This module is the state machine. Transcription and entity extraction feed it;
acting on the items is the skill engine's work, after confirmation.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class HeardName:
    """One name or organisation the transcription produced."""

    as_heard: str
    kind: str  # person | organisation
    in_glossary: bool = False


@dataclass
class VoiceRequest:
    """One voice note in the confirmation loop."""

    request_id: str
    transcript: str
    names: list[HeardName]
    confirmed: bool = False
    corrections: dict[str, str] = field(default_factory=dict)

    @property
    def needs_confirmation(self) -> bool:
        """Names that are not yet confirmed block acting — always, whether or
        not the glossary knows them: the glossary reduces mistakes, it does not
        license skipping the repeat-back."""
        return bool(self.names) and not self.confirmed


class Glossary:
    """The name glossary: heard form -> correct form. Editable without code —
    it is data, and corrections the CEO makes land here automatically."""

    def __init__(self, entries: dict[str, str] | None = None) -> None:
        self.entries: dict[str, str] = dict(entries or {})

    def correct(self, name: str) -> str:
        return self.entries.get(name.lower(), name)

    def learn(self, as_heard: str, corrected: str) -> None:
        """A correction the CEO made once is never misheard the same way again."""
        self.entries[as_heard.lower()] = corrected

    def knows(self, name: str) -> bool:
        return name.lower() in self.entries


def repeat_back_text(request: VoiceRequest, glossary: Glossary) -> str:
    """What the agent says before acting: the full names and organisations."""
    lines = []
    for name in request.names:
        corrected = glossary.correct(name.as_heard)
        if corrected != name.as_heard:
            lines.append(f"- {corrected} (heard as \"{name.as_heard}\")")
        else:
            lines.append(f"- {corrected}")
    if not lines:
        return ""
    return "I heard:\n" + "\n".join(lines) + "\nConfirm or correct before I act."


class VoiceLoop:
    """Drives one voice request through repeat-back, confirmation and correction."""

    def __init__(self, glossary: Glossary | None = None) -> None:
        self.glossary = glossary or Glossary()

    def intake(self, request_id: str, transcript: str, names: list[HeardName]) -> VoiceRequest:
        """A new voice note enters the loop. Extraction of names from the
        transcript is the transcription layer's work; the loop owns the rules."""
        for name in names:
            name.in_glossary = self.glossary.knows(name.as_heard)
        return VoiceRequest(request_id=request_id, transcript=transcript, names=names)

    def confirm(self, request: VoiceRequest) -> None:
        request.confirmed = True

    def correct(self, request: VoiceRequest, as_heard: str, corrected: str) -> None:
        """A correction confirms nothing by itself — but it teaches the glossary,
        and once every name has its correction the CEO still says the final yes.
        What she never has to do is correct the same name twice."""
        request.corrections[as_heard] = corrected
        self.glossary.learn(as_heard, corrected)

    def actionable(self, request: VoiceRequest) -> bool:
        """Whether the items may be acted on. Unconfirmed names block acting —
        this is the function the skill engine must consult, and there is no
        override path."""
        return not request.needs_confirmation

    def apply_corrections(self, request: VoiceRequest) -> str:
        """The transcript with confirmed corrections applied, for downstream work."""
        text = request.transcript
        for as_heard, corrected in request.corrections.items():
            text = text.replace(as_heard, corrected)
        for name in request.names:
            corrected = self.glossary.correct(name.as_heard)
            if corrected != name.as_heard:
                text = text.replace(name.as_heard, corrected)
        return text
