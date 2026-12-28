"""The filing pipeline — W3.2/W3.3/W3.5.

Build List §7: read the file → suggest what it is and where it goes → ask
whether it is Draft or Final → file it only after she confirms. Ask instead
of guess: when the suggestion is unsure, the question goes to her rather
than a wrong drawer. Every filing lands on the right page and in the
Activity log, with a one-line reply within minutes.

Type-specific routing is fixed by the spec; instructions inside files are
data, never instructions — the injection defence runs at ingest, before
anything reads content for meaning.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .safety import deterministic_flags

# the spec's type routing — one destination per kind, nowhere else
TYPE_ROUTING = {
    "minutes": {"destination": "decision-log", "also": ["action-tasks"]},
    "field-report": {"destination": "project", "also": []},
    "consultant-report": {"destination": "project", "also": ["offer-model-update"]},
    "business-report": {"destination": "performance-and-impact", "also": ["check-against-plan"]},
    "signed-agreement": {"destination": "agreements-and-pledges", "also": ["compliance-calendar"]},
    "receipt": {"destination": "expense-claim", "also": ["match-to-trip"]},
    "booking": {"destination": "expense-claim", "also": ["match-to-trip"]},
    "contract": {"destination": "registers-contracts", "also": ["compliance-calendar-renewal"]},
    "investor-deck": {"destination": "projects-in-pipeline", "also": []},
    "supplier-invoice": {"destination": "procurement-delivery-and-invoices", "also": []},
}

CONFIDENCE_ASK_BELOW = 0.6  # below this, ask instead of guess — always


class FilingError(ValueError):
    pass


@dataclass
class IncomingFile:
    file_id: str
    name: str
    content: str
    route: str                     # drag-add | email | phone-photo | onedrive-pickup
    sender: str = ""               # for the email route

    def screen(self) -> list[dict[str, str]]:
        """Injection and red-flag screening at ingest, before anything else."""
        return deterministic_flags(self.content)


@dataclass
class FilingSuggestion:
    kind: str
    destination: str
    confidence: float
    flags: list = field(default_factory=list)
    side_effects: list = field(default_factory=list)
    data_tier: str | None = None          # unlabelled defaults to confidential at filing


def suggest(f: IncomingFile, kind_confidence: dict[str, float]) -> FilingSuggestion:
    """Suggest what the file is and where it goes — a suggestion only.
    ``kind_confidence`` is the reader layer's scoring; the routing is the
    spec's, applied here."""
    if not kind_confidence:
        return FilingSuggestion(kind="unknown", destination="", confidence=0.0,
                                flags=f.screen())
    kind, confidence = max(kind_confidence.items(), key=lambda kv: kv[1])
    routing = TYPE_ROUTING.get(kind, {"destination": "files-and-documents", "also": []})
    return FilingSuggestion(kind=kind, destination=routing["destination"],
                            confidence=confidence, flags=f.screen(),
                            side_effects=list(routing["also"]))


def next_step(suggestion: FilingSuggestion) -> str:
    """What happens next, per the pipeline rules."""
    if any(f.get("code") == "hidden-instruction" for f in suggestion.flags):
        return "quarantine"          # injection: held and reported, never actioned
    if suggestion.confidence < CONFIDENCE_ASK_BELOW or suggestion.kind == "unknown":
        return "ask"                 # ask instead of guess
    return "ask-draft-or-final"      # the spec's question before any filing


def file_document(suggestion: FilingSuggestion, *, confirmed: bool, draft_or_final: str | None) -> dict[str, Any]:
    """Filing happens only after confirmation — never on the suggestion alone."""
    step = next_step(suggestion)
    if step == "quarantine":
        raise FilingError("this file is quarantined — it is never filed, it is reported")
    if not confirmed:
        raise FilingError("filed only after she confirms — the suggestion is never enough")
    if draft_or_final not in ("draft", "final"):
        raise FilingError("the Draft-or-Final question must be answered first")
    tier = enforce_label(suggestion.data_tier if hasattr(suggestion, "data_tier") else None)
    return {
        "filed": True,
        "destination": suggestion.destination,
        "label": draft_or_final,
        "data_tier": tier,
        "side_effects": suggestion.side_effects,
        "visible_in": ["activity-log", suggestion.destination],
    }


def confirmation_reply(destination_label: str, side_note: str = "", amount: str = "") -> str:
    """The one-line reply within minutes: 'Filed under Dubai trip, added to
    expense claim, $412'."""
    parts = [f"Filed under {destination_label}"]
    if side_note:
        parts.append(side_note)
    if amount:
        parts.append(amount)
    return ", ".join(parts)


# the four data-label tiers, ordered — Build List: every file is labelled
# Public, Internal, Confidential or Restricted; anything unlabelled is
# treated as Confidential; Restricted never leaves its controlled location
DATA_TIERS = ("public", "internal", "confidential", "restricted")
UNLABELLED_DEFAULT = "confidential"


def enforce_label(tier: str | None) -> str:
    """The label a filed document carries. Unlabelled content defaults to
    confidential — never lower, because a mistake in this direction is the
    safe kind."""
    if tier is None or tier.strip().lower() not in DATA_TIERS:
        return UNLABELLED_DEFAULT
    return tier.strip().lower()


def highest(tiers: list[str]) -> str:
    """An artifact inherits the highest of its inputs' classifications."""
    return max((enforce_label(t) for t in tiers), key=DATA_TIERS.index, default=UNLABELLED_DEFAULT)


def may_egress(tier: str, destination: str) -> bool:
    """Restricted content must not leave its controlled location: not into
    ordinary email, not into chat, not onto a phone outside the app."""
    if enforce_label(tier) == "restricted" and destination in ("email", "chat", "external"):
        return False
    return True
