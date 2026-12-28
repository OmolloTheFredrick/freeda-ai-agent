"""The review panel — see before you approve.

Build List §16/§106: every approval opens a review panel showing the draft —
the whole draft, not a summary — with Approve and send, Edit, Reject and
Remind me later, and 15 seconds to undo after approving. When several drafts
of the same kind are waiting, Approve all opens ONE review panel listing
every draft: nothing goes out unseen, and the same undo applies to each.
There is no blind batch approval anywhere in the system — "approve all" is a
panel, not a button that sends.
"""
from __future__ import annotations

from html import escape

from ...approval_ux import CARD_ACTIONS, UNDO_SECONDS
from ...items import Item

# the button labels exactly as the spec writes them
BUTTON_LABELS = {
    "approve": "Approve and send",
    "edit": "Edit",
    "reject": "Reject",
    "remind-me-later": "Remind me later",
}


def render_draft_card(item: Item, draft_text: str) -> str:
    """One draft inside the panel: the full text, then the four buttons."""
    buttons = "".join(
        f'<button class="card-action" data-action="{action}">{label}</button>'
        for action, label in BUTTON_LABELS.items())
    return (f'<article class="draft-card" data-item="{escape(item.item_id)}" '
            f'data-type="{escape(item.type_label)}">'
            f'<h3>{escape(item.title)}</h3>'
            f'<div class="draft-full-text">{escape(draft_text)}</div>'
            f'<div class="card-actions">{buttons}</div>'
            f'<p class="undo-note">You have {UNDO_SECONDS} seconds to undo after approving.</p>'
            f"</article>")


def render_review_panel(cards: list[tuple[Item, str]], *, kind: str = "") -> str:
    """The panel: one or many drafts, every one fully visible.

    ``cards`` pairs each item with its complete draft text. When several
    drafts of one kind wait, this is the panel "Approve all" opens — listing
    every draft, each decided on its own.
    """
    if not cards:
        raise ValueError("a review panel never opens empty — there is nothing to review")
    rendered = "".join(render_draft_card(item, text) for item, text in cards)
    heading = f"Review — {kind}" if kind else "Review"
    count_note = (f'<p class="count-note">{len(cards)} drafts waiting; each is decided on its own.</p>'
                  if len(cards) > 1 else "")
    return f"""<!doctype html>
<html><head><title>Ihsan — {escape(heading)}</title></head>
<body data-surface="review-panel">
<header><h1>{escape(heading)}</h1>{count_note}</header>
<main>{rendered}</main>
</body></html>"""


def validate_review_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="review-panel"' not in html:
        violations.append("not a review panel")
    for label in BUTTON_LABELS.values():
        if label not in html:
            violations.append(f"missing the button '{label}'")
    # nothing goes out unseen: the full draft text must be on the page
    if "draft-full-text" not in html:
        violations.append("no draft is visible — see before you approve is the rule")
    if f"{UNDO_SECONDS} seconds to undo" not in html:
        violations.append("the undo note is missing")
    # there is no blind batch action: no button may send everything at once
    for forbidden in ('data-action="approve-all"', "Send all", "Approve everything"):
        if forbidden in html:
            violations.append(f"blind batch approval is not a thing: found '{forbidden}'")
    return violations
