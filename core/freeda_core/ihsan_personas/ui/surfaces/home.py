"""The home page — three colour cards above the Needs-you list.

Build List §5/§12: the same list on laptop and phone; there is no separate
Needs-you page. Three colour cards, one per function, each showing how many
items need the CEO and how many are critical. Below: the Needs-you groups —
Overdue and Today always open, This week folds when long, Later folded to one
line, Remind me later at the bottom uncounted. The page is a pure function of
the scan result; nothing here decides or sends anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time
from html import escape

from ..design_system import FUNCTIONS, HOME_BAND
from ...escalation import effective_urgency
from ...scan_cycle import ScanResult


CARD_ROUTES = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}


def _card(function: str, counts: dict[str, int]) -> str:
    """One colour card as the design draws it: the function's colour, its name,
    how many need her, and the critical count as a chip on the colour — never
    a white strip shouting inside the card."""
    route = CARD_ROUTES[function]
    critical = counts["critical"]
    chip = (f'<span class="critical-chip">{critical} critical</span>' if critical
            else '<span class="critical-chip none">0 critical</span>')
    return (
        f'<a class="colour-card" data-function="{function}" href="{route}">'
        f'<span class="card-title">{escape(function.replace("-", " ").title())}</span>'
        f'<span class="need-count">{counts["needs-ceo"]} need you</span>'
        f'<span class="card-foot">{chip}<span class="open-link">Open &#8594;</span></span>'
        f"</a>"
    )


# the action word each type label earns — the design's fixed vocabulary
ACTION_WORDS = {"approval": "Review", "decision": "Decide", "alert": "Open",
                "deadline": "Open", "message": "Open"}


def _item_row(item, today) -> str:
    """One item as the design draws it: colour strip by function, type chip,
    bold title, when it is due, and one button to act — never two."""
    urgency = effective_urgency(item, today)
    if item.due and item.due < today:
        when = f'<span class="item-when overdue">Overdue</span>'
    elif item.due == today:
        when = '<span class="item-when overdue">Now</span>'
    elif item.due:
        when = f'<span class="item-when">{escape(item.due.isoformat())}</span>'
    else:
        when = '<span class="item-when"></span>'
    action = ACTION_WORDS.get(item.type_label, "Open")
    action_key = "open-review" if action == "Review" else action.lower()
    return (
        f'<li class="item item-{item.function}" data-item="{escape(item.item_id)}"'
        f' data-urgency="{urgency}" data-type="{item.type_label}" data-function="{item.function}">'
        f'<span class="type-chip">{escape(item.type_label)}</span>'
        f'<span class="item-body"><span class="item-title">{escape(item.title)}</span></span>'
        f'{when}'
        f'<button class="btn-act" data-action="{action_key}" data-item="{escape(item.item_id)}">{action}</button>'
        f"</li>"
    )


def greeting_word(now: time) -> str:
    """Time-of-day greeting — morning, afternoon, evening."""
    if now.hour < 12:
        return "morning"
    if now.hour < 17:
        return "afternoon"
    return "evening"


@dataclass
class HomeExtras:
    """Everything the right column and waiting-on-others need, injected."""
    briefing_available: bool = True
    todays_meetings: list[dict] = field(default_factory=list)   # title, time, note
    portal_unread: int = 0
    portal_urgent: int = 0
    key_numbers: dict = field(default_factory=dict)             # label -> value, each opening its page
    waiting_on_others: list = field(default_factory=list)       # items with status waiting-on
    now: time = field(default_factory=lambda: time(9, 0))


def render_right_column(scan: ScanResult, extras: HomeExtras) -> str:
    """The right column: briefing card, today's meetings, the board portal
    line, key numbers — each opening its page."""
    briefing = ""
    if extras.briefing_available:
        briefing = ('<div class="card" data-card="daily-briefing"><h3>Daily briefing</h3>'
                    '<a href="#briefing" class="listen-briefing" data-mic="false">'
                    '<span class="play">▶</span> Listen to the briefing</a>'
                    '<p class="speak-reminder">Or press Speak and say: Talk me through my day</p></div>')
    meetings = "".join(
        f'<li>{escape(str(m.get("time", "")))} {escape(str(m.get("title", "")))}'
        + (f' <span class="briefing-note">{escape(str(m.get("note", "")))}</span>' if m.get("note") else "")
        + "</li>"
        for m in extras.todays_meetings)
    meetings_card = (f'<div class="card" data-card="todays-meetings"><h3>Today\'s meetings</h3>'
                     f"<ul>{meetings}</ul></div>" if extras.todays_meetings else "")
    urgent_word = "none urgent" if extras.portal_urgent == 0 else f"{extras.portal_urgent} urgent"
    portal = (f'<div class="card" data-card="board-portal-line">'
              f'<a href="#portal" data-open="board-portal">'
              f"{extras.portal_unread} unread messages, {urgent_word}</a></div>")
    numbers = "".join(
        f'<li><a href="#{escape(str(k))}" data-open="key-number">{escape(str(k))}: {escape(str(v))}</a></li>'
        for k, v in extras.key_numbers.items())
    numbers_card = (f'<div class="card" data-card="key-numbers"><h3>Key numbers</h3><ul>{numbers}</ul></div>'
                    if extras.key_numbers else "")
    return f'<aside class="right-column">{briefing}{meetings_card}{portal}{numbers_card}</aside>'


def render_waiting_on_others(items, today) -> str:
    """Waiting on others on home: late or due this week only, most urgent
    first, with a link to the full list. The agent chases; the page shows."""
    week_end = today.fromordinal(today.toordinal() + (7 - today.weekday()))
    visible = [i for i in items
               if i.status.startswith("waiting-on")
               and (i.due is None or i.due <= week_end)]
    if not visible:
        return ""
    rows = "".join(
        f'<li data-late="{str(i.due is not None and i.due < today).lower()}">'
        f'{escape(i.title)}'
        + (f' — {escape(i.lead)}' if i.lead else "")
        + (f' (due {i.due.isoformat()})' if i.due else "")
        + "</li>"
        for i in visible)
    return (f'<section data-panel="waiting-on-others"><h2>Waiting on others ({len(visible)})</h2>'
            f"<ul>{rows}</ul>"
            f'<a href="#waiting-on-others" data-open="waiting-on-others-full">full list</a></section>')



def render_home(scan: ScanResult, extras: HomeExtras | None = None) -> str:
    """The whole home page as HTML, most urgent first, exactly one list."""
    extras = extras or HomeExtras()
    groups = scan.needs_you
    total = sum(scan.counts[f]["needs-ceo"] for f in scan.counts)
    critical = sum(scan.counts[f]["critical"] for f in scan.counts)
    overdue_count = len(groups.overdue)
    greeting = (f"Good {greeting_word(extras.now)}. {total} things need you"
                + (f", {sum(1 for i in groups.today if i.needs_ceo)} of them today"
                   if any(i.needs_ceo for i in groups.today) else "")
                + (f', <span class="overdue-note">{overdue_count} '
                   f'{"is" if overdue_count == 1 else "are"} overdue</span>' if overdue_count else ""))
    cards = "".join(
        _card(function, scan.counts[function])
        for function in ("investments", "governance", "my-office")
    )

    def band(name: str, items, *, folded: bool = False, always_open: bool = False) -> str:
        state = "open" if always_open or not folded else "folded"
        if not items:
            return (f'<section data-band="{name}" data-state="{state}" class="empty">'
                    f"Nothing {name.lower()} today</section>")
        rows = "".join(_item_row(i, scan.on) for i in items)
        return (f'<section data-band="{name}" data-state="{state}">'
                f"<h2>{escape(name)} ({len(items)})</h2><ul>{rows}</ul></section>")

    remind = ""
    if groups.remind_me_later:
        rows = "".join(
            f'<li>{escape(i.title)} — back {i.snoozed_until.isoformat() if i.snoozed_until else "soon"}'
            f' <button>Bring back now</button></li>'
            for i in groups.remind_me_later)
        remind = (f'<section data-band="remind-me-later" data-state="folded">'
                  f"<h2>Remind me later ({len(groups.remind_me_later)})</h2><ul>{rows}</ul></section>")

    return f"""<!doctype html>
<html><head><title>Ihsan — Needs you</title></head>
<body data-surface="home">
<header class="band" style="background:{HOME_BAND}">
  <div class="top-bar" data-elements="search-or-ask speak add-file record date-and-place ceo-initials"></div>
  <p class="greeting">{greeting}</p>
  <h1>Needs you</h1>
  <a class="what-is-this" href="#what">What is this?</a>
</header>
<main>
  <div class="colour-cards">{cards}</div>
  {band("Overdue", groups.overdue, always_open=True)}
  {band("Today", groups.today, always_open=True)}
  {band("This week", groups.this_week, folded=groups.this_week_folded)}
  {band("Later", groups.later, folded=True)}
  {remind}
  {render_waiting_on_others(scan.needs_you.all_active(), scan.on)}
  {render_right_column(scan, extras)}
</main>
</body></html>"""


def validate_home_html(html: str) -> list[str]:
    """The home page contract as checks over the rendered HTML."""
    violations: list[str] = []
    for needle in ('data-band="Overdue"', 'data-band="Today"', 'data-band="This week"',
                   'data-band="Later"', 'data-function="investments"',
                   'data-function="governance"', 'data-function="my-office"',
                   "What is this?"):
        if needle not in html:
            violations.append(f"home page missing {needle}")
    if "notifications-bell" in html or "bell" in html.lower().replace("bellwether", ""):
        violations.append("there is no notifications bell")
    if 'data-state="open"' not in html:
        violations.append("Overdue and Today are always open")
    if "yellow" in html.lower():
        violations.append("yellow is not used anywhere")
    return violations
