"""The phone's More screen.

Build List §5: her three functions with their counts, then Board portal,
Activity log, Settings, Files and documents (opens SharePoint) and Help and
tour. The order is fixed — functions first because they are work, utilities
after. Counts count only what needs the CEO, same rule as every badge in the
system.
"""
from __future__ import annotations

from html import escape

from ..design_system import FUNCTIONS

# display names as the menu shows them
FUNCTION_NAMES = {"investments": "Investments", "governance": "Governance and operations", "my-office": "My office"}

# the fixed entries after the three functions, in spec order
MORE_UTILITIES = ("Board portal", "Activity log", "Settings", "Files and documents", "Help and tour")
# Files and documents opens SharePoint — it is a door out, not a page inside
SHAREPOINT_ENTRIES = frozenset({"Files and documents"})


def render_more(counts: dict[str, int]) -> str:
    """``counts`` maps function key → number of items needing the CEO."""
    function_rows = "".join(
        f'<li class="more-function" data-function="{escape(key)}">'
        f'<span class="swatch" style="background:{spec["colour"]}"></span>'
        f'{escape(FUNCTION_NAMES[key])}'
        f'<span class="count" data-count="{counts.get(key, 0)}">{counts.get(key, 0)}</span></li>'
        for key, spec in FUNCTIONS.items())
    utility_rows = "".join(
        f'<li class="more-utility" data-entry="{escape(name)}"'
        + (' data-external="sharepoint"' if name in SHAREPOINT_ENTRIES else "")
        + f'>{escape(name)}</li>'
        for name in MORE_UTILITIES)
    return f"""<!doctype html>
<html><head><title>Ihsan — More</title></head>
<body data-surface="phone-more">
<header><h1>More</h1></header>
<main>
<ul class="functions">{function_rows}</ul>
<ul class="utilities">{utility_rows}</ul>
</main>
</body></html>"""


# the phone mockup's rows link where a real page exists — the function pages
# open 'as on the laptop, fitted to the phone' during the trial. Entries with
# no page yet render as rows without a link: an honest row, not a dead link.
FUNCTION_LINKS = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}
UTILITY_LINKS = {"Board portal": "/portal", "Activity log": "/activity-log", "Settings": "/settings"}


def render_more_phone(counts: dict[str, int], *, portal_unread: int = 0) -> str:
    """The More screen as the phone mockup draws it: the dark-chrome-free page,
    section header, rows with the function dots, count pills and chevrons, and
    the fixed bottom bar — the same product, the phone's shape."""
    from .icons import icon
    mic_icon = icon("mic", 20)

    function_rows = "".join(
        f'<a class="mrow more-function" data-function="{escape(key)}" href="{FUNCTION_LINKS[key]}">'
        f'<span class="swatch" style="background:{spec["colour"]}"></span>'
        f'<span class="mrowlabel">{escape(FUNCTION_NAMES[key])}</span>'
        f'<span class="mpill" data-count="{counts.get(key, 0)}">{counts.get(key, 0)} need you</span>'
        f'<span class="mchev">&#8250;</span></a>'
        for key, spec in FUNCTIONS.items())

    utility_html = []
    for name in MORE_UTILITIES:
        attrs = ' data-external="sharepoint"' if name in SHAREPOINT_ENTRIES else ""
        if name in SHAREPOINT_ENTRIES:
            # the external arrow as the mockup draws it — a door out, not a page inside
            utility_html.append(
                f'<div class="mrow more-utility" data-entry="{escape(name)}"{attrs}>'
                f'<span class="swatch none"></span><span class="mrowlabel">{escape(name)}</span>'
                f'<span class="mchev">&#8599;</span></div>')
            continue
        pill = f"{portal_unread} unread" if name == "Board portal" and portal_unread else ""
        colour = "#1e2a5a" if name == "Board portal" else ""
        utility_html.append(_utility_row(name, colour, pill, UTILITY_LINKS.get(name), attrs))
    utilities = "".join(utility_html)
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ihsan — More</title><link rel="stylesheet" href="/static/mobile.css"></head>
<body data-surface="phone-more">
<main class="mwrap">
<h1 class="moremhead">More</h1>
<p class="moresub">Everything else, as on the laptop.</p>
<p class="mgroup">Your three functions</p>
{function_rows}
<div class="moreutils">{utilities}</div>
</main>
<nav class="mbar" data-bar="workspace">
<a href="/m">Home</a>
<a href="/speak" class="mspeak" data-speak="true">{mic_icon}<small>Speak</small></a>
<a href="/record" data-record="true">Record</a>
<a href="/more" class="on">More</a>
</nav>
</body></html>"""


def _utility_row(name, colour, pill, href, extra_attrs=""):
    dot = f'<span class="swatch" style="background:{colour}"></span>' if colour else '<span class="swatch none"></span>'
    pill_html = f'<span class="mpill">{escape(pill)}</span>' if pill else ""
    inner = f'{dot}<span class="mrowlabel">{escape(name)}</span>{pill_html}<span class="mchev">&#8250;</span>'
    attrs = f' data-entry="{escape(name)}"{extra_attrs}'
    if href:
        return f'<a class="mrow more-utility" href="{href}"{attrs}>{inner}</a>'
    return f'<div class="mrow more-utility"{attrs}>{inner}</div>'


def validate_more_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="phone-more"' not in html:
        violations.append("not the More screen")
    if html.count("more-function") != 3:
        violations.append("More opens with exactly the three functions")
    for entry in MORE_UTILITIES:
        if entry not in html:
            violations.append(f"More missing '{entry}'")
    if 'data-external="sharepoint"' not in html:
        violations.append("Files and documents must open SharePoint, not an internal page")
    # utilities come after the functions — the order is fixed
    first_utility = min((html.index(e) for e in MORE_UTILITIES if e in html), default=-1)
    last_function = html.rindex("more-function") if "more-function" in html else 0
    if first_utility != -1 and first_utility < last_function:
        violations.append("utilities never precede the functions")
    return violations
