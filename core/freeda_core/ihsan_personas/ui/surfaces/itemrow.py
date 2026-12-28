"""The canonical item row — one anatomy everywhere.

The mockups draw every item identically across home and the three function
pages: the function colour strip on the left, the type chip with its tint,
the bold title, one line of explanation in plain words, the source link in
blue, when it is due on the right, and exactly one control — a link that opens
the item in full. Nothing approves from the row: see before you approve is the
rule, so the row only ever navigates. Four
renderers used to draw their own variations; they all draw this now.
"""
from __future__ import annotations

from html import escape

from ...escalation import effective_urgency
from .icons import icon

ACTION_WORDS = {"approval": "Review", "decision": "Decide", "alert": "Open",
                "deadline": "Open", "message": "Open"}
TYPE_ICONS = {"alert": "alert", "approval": "approval", "decision": "decision",
              "deadline": "deadline", "message": "message"}


def render_item_row(item, today) -> str:
    urgency = effective_urgency(item, today)
    if item.due and item.due < today:
        when = '<span class="item-when overdue">Overdue</span>'
    elif item.due == today:
        when = '<span class="item-when overdue">Now</span>'
    elif item.due:
        when = f'<span class="item-when">{escape(item.due.isoformat())}</span>'
    else:
        when = '<span class="item-when"></span>'
    action = ACTION_WORDS.get(item.type_label, "Open")
    icon_name = TYPE_ICONS.get(item.type_label, "")
    icon_html = icon(icon_name) if icon_name else ""
    explanation = (f'<span class="item-explanation">{escape(item.explanation)}</span>'
                   if item.explanation else "")
    source = (f'<a class="source-link" href="#source">{escape(item.source)} &#8594;</a>'
              if item.source else "")
    return (
        f'<li class="item item-{item.function}" data-item="{escape(item.item_id)}"'
        f' data-urgency="{urgency}" data-type="{item.type_label}" data-function="{item.function}">'
        f'<span class="type-chip">{icon_html} {escape(item.type_label)}</span>'
        f'<span class="item-body"><span class="item-title">{escape(item.title)}</span>'
        f'{explanation}{source}</span>'
        f'{when}'
        f'<a class="btn-act" href="/review/{escape(item.item_id)}">{action}</a>'
        f"</li>"
    )

def routine_fold_line(routine_items) -> str:
    """The design's folded routine line: not a bare count but what the agent
    is doing — 'ROUTINE · 6 — 2 in progress · 1 waiting on others. Nothing
    needed from you.' Every segment is counted from the items themselves;
    'nothing needed' is said only when it is true — when everything routine
    is waiting on someone else or done, never as a stock phrase."""
    total = len(routine_items)
    if not total:
        return "0 routine"
    in_progress = sum(1 for i in routine_items if i.status == "in-progress")
    waiting = sum(1 for i in routine_items if i.status == "waiting-on")
    parts = []
    if in_progress:
        parts.append(f"{in_progress} in progress")
    if waiting:
        parts.append(f"{waiting} waiting on others")
    composition = f" — {' · '.join(parts)}" if parts else ""
    nothing_needed = " Nothing needed from you." if waiting + sum(
        1 for i in routine_items if i.done) == total else ""
    return f"{total} routine{composition}.{nothing_needed}".replace("..", ".")
