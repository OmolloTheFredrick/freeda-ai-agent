"""Drafting in her voice — W7.5.

EA design §5: emails are drafted in her voice, from a writing style guide
built out of her actual work — and confirmed with the client before it is
trusted. The guide is data: greetings, sign-offs, tone rules, words she uses
and words she never uses. Until she confirms it, drafts go out in a plain
neutral voice marked as unstyled — a draft that pretends to be her before
she has agreed what she sounds like is worse than no voice at all.

The guide is per-relationship where it needs to be: how she writes to the
board chair is not how she writes to a supplier.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class StyleGuide:
    """Her voice as data. Nothing here is applied until she confirms it."""
    confirmed: bool = False
    greeting: str = "Dear"
    sign_off: str = "Best regards"
    tone_rules: list[str] = field(default_factory=list)      # e.g. "short sentences", "no exclamation marks"
    words_she_uses: list[str] = field(default_factory=list)
    words_she_never_uses: list[str] = field(default_factory=list)
    per_relationship: dict = field(default_factory=dict)     # relationship-type -> overrides


class StyleError(ValueError):
    pass


def derive_style_guide(sent_samples: list[str]) -> StyleGuide:
    """Build a candidate guide from her sent work — the raw material, still
    unconfirmed. Extraction is deliberately simple and honest: common
    greetings and sign-offs, nothing invented."""
    guide = StyleGuide(confirmed=False)
    greetings = []
    sign_offs = []
    for sample in sent_samples:
        first = sample.strip().splitlines()[0] if sample.strip() else ""
        if first.lower().startswith(("dear", "hi", "hello", "salaam", "good")):
            greetings.append(first.rstrip(",:"))
        for line in reversed(sample.strip().splitlines()):
            if line.strip() and len(line) < 60 and not line.strip().endswith((".", "?")):
                sign_offs.append(line.strip().rstrip(","))
                break
    if greetings:
        guide.greeting = max(set(greetings), key=greetings.count).split()[0]
    if sign_offs:
        guide.sign_off = max(set(sign_offs), key=sign_offs.count)
    return guide


def style_draft(body: str, recipient_name: str, guide: StyleGuide,
                *, relationship: str | None = None) -> dict:
    """Apply her voice to a draft — or refuse to pretend.

    Returns the styled draft plus whether it is in her confirmed voice.
    An unconfirmed guide yields the neutral draft with ``styled=False`` so
    the CEO can see exactly what is and is not her voice yet.
    """
    overrides = guide.per_relationship.get(relationship, {}) if relationship else {}
    greeting = overrides.get("greeting", guide.greeting)
    sign_off = overrides.get("sign_off", guide.sign_off)

    if not guide.confirmed:
        return {"text": body, "styled": False,
                "note": "plain voice — the style guide is not yet confirmed by the client"}

    text = f"{greeting} {recipient_name},\n\n{body.strip()}\n\n{sign_off}"
    for never in guide.words_she_never_uses:
        if re.search(rf"\b{re.escape(never)}\b", text, re.I):
            raise StyleError(f"the draft uses '{never}', which she never uses — redraft")
    return {"text": text, "styled": True, "note": ""}
