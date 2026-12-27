"""The home page — three colour cards above the Needs-you list.

Build List §5/§12: the same list on laptop and phone; there is no separate
Needs-you page. Three colour cards, one per function, each showing how many
items need the CEO and how many are critical. Below: the Needs-you groups —
Overdue and Today always open, This week folds when long, Later folded to one
line, Remind me later at the bottom uncounted. The page is a pure function of
the scan result; nothing here decides or sends anything.
"""
from __future__ import annotations

from html import escape

from ..design_system import FUNCTIONS, HOME_BAND
from ..escalation import effective_urgency
from ..scan_cycle import ScanResult


def _card(function: str, counts: dict[str, int]) -> str:
    spec = FUNCTIONS[function]
    return (
        f'<div class="card" data-function="{function}" '
        f'style="background:{spec["colour"]};color:{spec["text"]}">'
        f'<h3>{escape(function.replace("-", " ").title())}</h3>'
        f'<p class="needs-ceo">{counts["needs-ceo"]} need you</p>'
        f'<p class="critical" style="color:red;background:white">{counts["critical"]} critical</p>'
        f"</div>"
    )


def _item_row(item, today) -> str:
    urgency = effective_urgency(item, today)
    due = item.due.isoformat() if item.due else ""
    return (
        f'<li class="item" data-urgency="{urgency}" data-type="{item.type_label}">'
        f'<span class="type-label">{escape(item.type_label)}</span> '
        f'<span class="title">{escape(item.title)}</span> '
        f'<span class="due">{escape(due)}</span>'
        f"</li>"
    )


def render_home(scan: ScanResult) -> str:
    """The whole home page as HTML, most urgent first, exactly one list."""
    groups = scan.needs_you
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
