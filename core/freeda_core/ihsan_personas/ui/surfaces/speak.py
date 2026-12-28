"""The Speak surface — the voice interaction panel.

Voice section of the Build List: Speak is the only microphone, on every page
and in the phone's bottom bar. Anything going outside Ihsan is read back and
confirmed first. Level-3 actions stay blocked by voice as everywhere else.
The home briefing card's "Listen to the briefing" is a play link, not a
microphone.

This surface renders the loop's states; the rules themselves live in
``voice_loop.py`` — the panel never decides what is actionable, it only
shows what the kernel says.
"""
from __future__ import annotations

from html import escape

from .icons import icon
from ...voice_loop import VoiceRequest, repeat_back_text, Glossary

SPEAK_STATES = ("idle", "listening", "read-back", "confirmed")


def render_speak_button() -> str:
    """The one microphone — big, labelled, in the middle of the bottom bar."""
    return ('<button class="speak-button" data-mic="true" aria-label="Speak">'
            "<span>Speak</span></button>")


def render_listen_link() -> str:
    """The briefing's listen control: a play symbol, never a microphone."""
    return ('<a href="#briefing" class="listen-briefing" data-mic="false">'
            f'<span class="play">{icon("play", 12)}</span> Listen to the briefing</a>')


def render_speak_panel(request: VoiceRequest | None, state: str, glossary: Glossary) -> str:
    if state not in SPEAK_STATES:
        raise ValueError(f"'{state}' is not a speak state")
    body = ""
    if state == "idle":
        body = ('<p class="mu">Press Speak and ask. Nothing is listening until you press — '
                'the microphone is yours, never the room&#8217;s.</p>')
    if state == "listening":
        body = '<p class="listening" data-state="listening">Listening…</p>'
    elif state in ("read-back", "confirmed") and request is not None:
        text = repeat_back_text(request, glossary)
        if text:
            lines = "".join(
                f"<li>{escape(line.lstrip('- '))}</li>"
                for line in text.splitlines() if line.startswith("- "))
            body = (f'<div class="read-back" data-state="{state}">'
                    f"<p>I heard:</p><ul>{lines}</ul>"
                    f"<p>Confirm or correct before I act.</p>"
                    + ('<div class="read-back-actions">'
                       '<button data-action="confirm">Confirm</button>'
                       '<button data-action="correct">Correct</button></div>'
                       if state == "read-back" else '<p class="confirmed-note">Confirmed.</p>')
                    + "</div>")
            if request.needs_confirmation and state == "confirmed":
                raise ValueError("a request with unconfirmed names can never render as confirmed")
        elif state == "read-back":
            body = ('<div class="read-back" data-state="read-back">'
                    "<p>Nothing to confirm — no names in this request.</p></div>")
    return f"""<!doctype html>
<html><head><title>Ihsan — Speak</title></head>
<body data-surface="speak">
{render_speak_button()}
<main data-state="{state}">{body}</main>
</body></html>"""


def validate_speak_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="speak"' not in html:
        violations.append("not the speak surface")
    # Speak is the only microphone: exactly one element may carry the mic
    if html.count('data-mic="true"') != 1:
        violations.append("exactly one microphone exists — Speak is the only one")
    # acting is never offered inside the read-back: confirm and correct are all there is
    for forbidden in ('data-action="act"', 'data-action="send"', "Act now"):
        if forbidden in html:
            violations.append(f"voice never skips confirmation: found '{forbidden}'")
    return violations
