"""The workspace on the phone — the same app, the phone's shape.

The recording-meetings mockup is the ground truth: the needs-you list in
the phone's width, the colour strips, and the fixed bottom bar — Home,
Speak (the mic, central and prominent), Record, More. Nothing here is a
different product; the items are the scan's own, the actions are the same
four. The desktop shell is not shrunk — the phone gets its own layout, as
the mockups draw it.
"""
from __future__ import annotations

from html import escape

from ...escalation import CRITICAL, effective_urgency
from .icons import icon
from .itemrow import TYPE_ICONS


def render_mobile_home(scan) -> str:
    """The phone's needs-you: grouped overdue/today/this week, each item a
    strip in its function colour, the count line in small type."""
    items = scan.needs_you.all_active()
    counts = scan.counts
    total = scan.ceo_badge_count

    def relative_when(item) -> tuple[str, bool]:
        """The design's second line in the phone's own words — 'Overdue 1 day',
        'Due today', 'Due Tuesday'. The model is day-level, so the phrasing is
        day-level; hours would invent precision the data does not carry.
        Returns (text, urgent) — urgent lines render red as the design draws them."""
        if not item.due:
            return "", False
        gap = (item.due - scan.on).days
        if gap < 0:
            days = -gap
            return f"Overdue {days} day{'s' if days != 1 else ''}", True
        if gap == 0:
            return "Due today", effective_urgency(item, scan.on) == CRITICAL
        if gap == 1:
            return "Due tomorrow", False
        if gap < 7:
            return f"Due {item.due.strftime('%A')}", False
        return f"Due {item.due.strftime('%B %-d')}", False

    def row(item):
        colour = {"investments": "#0f6f58", "governance": "#f0a020", "my-office": "#1d5fb0"}[item.function]
        when, urgent = relative_when(item)
        type_icon = icon(TYPE_ICONS[item.type_label], 12) if item.type_label in TYPE_ICONS else ""
        detail = when or item.type_label
        cls = "mwhen mred" if urgent else "mwhen"
        return (f'<a class="mitem" style="--c:{colour}" href="/review/{escape(item.item_id)}">'
                f'<span class="mchip">{type_icon}</span>'
                f'<span class="mmain"><b>{escape(item.title)}</b>'
                f'<small class="{cls}">{escape(detail)}</small></span>'
                f'<span class="mchev">&#8250;</span></a>')

    overdue = [i for i in items if i.due and i.due < scan.on]
    today = [i for i in items if i.due == scan.on]
    rest = [i for i in items if i not in overdue and i not in today]

    def group(label, group_items):
        if not group_items:
            return ""
        return f'<p class="mgroup">{label} · {len(group_items)}</p>' + "".join(row(i) for i in group_items)

    # the design's red subline under the greeting: '1 is overdue · 7 today'
    parts = []
    if overdue:
        parts.append(f"{len(overdue)} {'is' if len(overdue) == 1 else 'are'} overdue")
    if today:
        parts.append(f"{len(today)} today")
    overdue_line = f'<b class="mred">{" · ".join(parts)}</b>' if parts else ""
    area_cards = "".join(
        f'<div style="background:{colour}">{label}<br><br>{counts.get(key, {}).get("needs-ceo", 0)} need you</div>'
        for key, colour, label in [
            ("investments", "#0f6f58", "Investments (Investment Analyst)"),
            ("governance", "#f0a020", "Governance and operations (Chief of Staff)"),
            ("my-office", "#1d5fb0", "My office (EA)")])
    snoozed = scan.needs_you.remind_me_later
    if snoozed:
        returns = min((i.snoozed_until for i in snoozed if i.snoozed_until), default=None)
        back = f" — first back {returns.strftime('%A')}" if returns else ""
        remind_line = f'<p class="mremind">Remind me later · {len(snoozed)}{back}</p>'
    else:
        remind_line = ""
    body = (
        '<input class="msearch" placeholder="Search or ask the agent">'
        f'<h2>Good morning. {total} things need you.</h2>{overdue_line}'
        f'<div class="mar">{area_cards}</div>'
        + group("Overdue", overdue) + group("Today", today) + group("This week", rest)
        + remind_line)
    mic_icon = icon("mic", 20)
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ihsan</title><link rel="stylesheet" href="/static/mobile.css"></head>
<body data-surface="mobile-workspace">
<main class="mwrap">{body}</main>
<nav class="mbar" data-bar="workspace">
<a href="/m" class="on">Home</a>
<a href="/speak" class="mspeak" data-speak="true">{mic_icon}<small>Speak</small></a>
<a href="/record" data-record="true">Record</a>
<a href="/more">More</a>
</nav>
</body></html>"""
