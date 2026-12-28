"""The phone shell — same list, bottom bar, approve flow.

Build List §5: the phone home is the same list as the laptop home, headed
Needs you, with the three colour cards above it; there is no separate Needs
you tab or page. The bottom bar on every screen is Home, Speak (the big
button in the middle, labelled), Record and More. Tapping an item opens it in
full with Approve and send / Edit / Reject / Remind me later and 15 seconds
to undo. Voice never bypasses anything: level 3 stays blocked by voice as
everywhere else.
"""
from __future__ import annotations

from html import escape

from ...scan_cycle import ScanResult
from .home import render_home

BOTTOM_BAR = ("Home", "Speak", "Record", "More")
MORE_ENTRIES = ("investments", "governance", "my-office",
                "Board portal", "Activity log", "Settings", "Files and documents", "Help and tour")


def render_phone_home(scan: ScanResult) -> str:
    """The phone home: the laptop list plus the bottom bar. The middle button
    is Speak, big and labelled — the only microphone."""
    body = render_home(scan)
    # reuse the same list markup; the phone shell wraps it
    buttons = []
    for entry in BOTTOM_BAR:
        big = ' data-big="true"' if entry == "Speak" else ""
        buttons.append(f'<button data-bar="{entry.lower()}"{big}>{escape(entry)}</button>')
    bar_html = '<nav class="bottom-bar">' + "".join(buttons) + "</nav>"
    return body.replace("</body>", bar_html + "</body>").replace(
        'data-surface="home"', 'data-surface="phone-home"')


def render_item_card(item, *, undo_seconds: int = 15) -> str:
    """An item opened in full on the phone: for an email, To / Subject / the
    draft and its attachments; the four actions; the undo window stated."""
    actions = "".join(f'<button data-action="{a}">{a.replace("-", " ").title()}</button>'
                      for a in ("approve-and-send", "edit", "reject", "remind-me-later"))
    return (
        f'<div class="item-card" data-item="{escape(item.item_id)}">'
        f'<h2>{escape(item.title)}</h2>'
        f'<div class="actions">{actions}</div>'
        f'<p class="undo-note" data-undo-seconds="{undo_seconds}">'
        f"You have {undo_seconds} seconds to undo after approving</p>"
        f"</div>"
    )


def validate_phone_html(html: str) -> list[str]:
    violations: list[str] = []
    for entry in BOTTOM_BAR:
        if f'data-bar="{entry.lower()}"' not in html:
            violations.append(f"phone bottom bar missing {entry}")
    if 'data-big="true"' not in html:
        violations.append("Speak is the big button in the middle, labelled")
    if 'data-bar="needs-you"' in html or 'data-bar="needsyou"' in html:
        violations.append("there is no separate Needs you tab or page")
    return violations
