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


def validate_more_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="phone-more"' not in html:
        violations.append("not the More screen")
    if html.count('class="more-function"') != 3:
        violations.append("More opens with exactly the three functions")
    for entry in MORE_UTILITIES:
        if entry not in html:
            violations.append(f"More missing '{entry}'")
    if 'data-external="sharepoint"' not in html:
        violations.append("Files and documents must open SharePoint, not an internal page")
    # utilities come after the functions — the order is fixed
    first_utility = min((html.index(e) for e in MORE_UTILITIES if e in html), default=-1)
    last_function = html.rindex('class="more-function"') if 'class="more-function"' in html else 0
    if first_utility != -1 and first_utility < last_function:
        violations.append("utilities never precede the functions")
    return violations
