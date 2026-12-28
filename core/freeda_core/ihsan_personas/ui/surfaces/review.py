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


def render_draft_card(item: Item, draft_text: str, *, undo_left: int | None = None,
                      include_approve: bool = True) -> str:
    """One draft inside the panel: the full text, then the four buttons.

    When the item was just approved and its undo window is still open, the
    buttons are replaced by the approved state and the undo affordance —
    approving again is not a thing, and undoing is only a thing inside the window.
    ``include_approve`` is false for items that are not approvals: the kernel
    refuses to approve them, so the button is never offered — the surface does
    not show what cannot act.
    """
    labels = dict(BUTTON_LABELS) if include_approve else {
        k: v for k, v in BUTTON_LABELS.items() if k != "approve"}
    if undo_left is not None:
        actions_html = (
            f'<div class="card-actions approved-state">'
            f'<span class="approved-note">Approved — nothing has been sent yet.</span>'
            f'<button class="card-action undo-action" data-action="undo" '
            f'data-item="{escape(item.item_id)}">Undo</button>'
            f'<span class="undo-countdown" data-undo-left="{undo_left}">'
            f'{undo_left}s left to undo</span></div>')
    else:
        buttons = "".join(
            f'<button class="card-action" data-action="{action}">{label}</button>'
            for action, label in labels.items())
        actions_html = (f'<div class="card-actions">{buttons}</div>'
                        f'<p class="undo-note">You have {UNDO_SECONDS} seconds to undo after approving.</p>')
    if draft_text:
        body = f'<div class="draft-full-text">{escape(draft_text)}</div>'
    else:
        # no draft exists — the honest full view is the item's own detail,
        # and the page says that rather than inventing content
        detail = item.explanation or "No further detail on this item."
        source = f'<p class="draft-source">{escape(item.source)}</p>' if item.source else ""
        body = (f'<div class="draft-full-text no-draft">'
                f'<p>{escape(detail)}</p>{source}'
                f'<p class="no-draft-note">This {escape(item.type_label)} carries no draft — '
                f'there is nothing to approve.</p></div>')
    if item.attachments:
        att_rows = "".join(
            f'<li class="attachment-row">{escape(str(label))}'
            + (f'<small>{pages} page{"s" if pages != 1 else ""}</small>' if pages else "")
            + "</li>"
            for label, pages in ((a[0], a[1] if len(a) > 1 else 0) for a in item.attachments))
        attachments_html = (f'<div class="draft-attachments"><p class="attachments-head">Attachments</p>'
                            f'<ul>{att_rows}</ul></div>')
    else:
        attachments_html = ""
    return (f'<article class="draft-card" data-item="{escape(item.item_id)}" '
            f'data-type="{escape(item.type_label)}">'
            f'<h3>{escape(item.title)}</h3>'
            f'{body}'
            f'{attachments_html}'
            f'{actions_html}'
            f"</article>")


def render_review_page(item: Item, *, undo_left: int | None = None) -> str:
    """The full page one item opens into — what tapping it on the phone or
    clicking Review on the laptop navigates to (Build List §5/§16).

    Shell assets included: the page is server-rendered state like every
    other, and the card actions post through the same interactions layer.
    """
    include_approve = item.type_label == "approval"
    card = render_draft_card(item, item.draft_text, undo_left=undo_left,
                             include_approve=include_approve)
    type_line = f'{item.type_label} · {item.function}'
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ihsan — Review</title><link rel="stylesheet" href="/static/ihsan.css">
<link rel="stylesheet" href="/static/mobile.css"></head>
<body data-surface="review-panel">
<header class="review-head"><a class="review-back" href="/">&#8592; Home</a>
<h1>Review</h1><p class="review-type">{escape(type_line)}</p></header>
<main>{card}</main>
<script src="/static/ihsan.js"></script>
</body></html>"""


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
