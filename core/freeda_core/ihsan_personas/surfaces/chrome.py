"""The shared chrome — the same frame on every page, as the design requires.

The PDFs are unambiguous: dark navy top bar with search, Speak, Add a file,
Record, date-and-place and the CEO initials; a light sidebar with Dashboard,
Needs you and its red count, the three functions in their colours, Files and
documents (external), Activity log, Settings. Renderers produce page content;
the chrome wraps it. One implementation, every page — a frame per page would
drift, and the design's whole point is that it never changes.
"""
from __future__ import annotations

import re
from html import escape

NAVY = "#12213a"

# the function colours as the design fixes them — green, amber, blue
FUNCTION_COLOURS = {
    "investments": ("#1e7a4d", "Investments", "Investment Analyst"),
    "governance": ("#d98e04", "Governance and operations", "Chief of Staff"),
    "my-office": ("#1f5fa8", "My office", "EA"),
}

ROUTE_FOR_FUNCTION = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}

CSS_LINK = '<link rel="stylesheet" href="/static/ihsan.css">'


def top_bar(today_label: str = "", place: str = "Nairobi") -> str:
    return f'''<header class="chrome-topbar">
  <div class="brand"><span class="brand-chip">I</span><span class="brand-text">Ihsan Fund<br><small>Agent workspace</small></span></div>
  <div class="topbar-search"><input type="search" placeholder="Search or ask: When is the board meeting?" data-search-or-ask="true"></div>
  <button class="btn-speak" data-speak="true">&#127908; Speak</button>
  <button class="btn-light" data-add-file="true">&#8682; Add a file</button>
  <button class="btn-light" data-record="true"><span class="rec-dot"></span> Record</button>
  <span class="date-place">{escape(today_label)}{' · ' + escape(place) if place else ''}</span>
  <span class="ceo-initials">CEO</span>
</header>'''


def sidebar(current: str, counts: dict[str, int] | None = None, total: int = 0) -> str:
    counts = counts or {}
    rows = [f'<a class="nav-row {"nav-current" if current == "/" else ""}" href="/">Dashboard</a>']
    badge = f'<span class="red-count">{total}</span>' if total else ""
    rows.append(f'<a class="nav-row nav-needs" href="/">Needs you {badge}</a>')
    for function, (colour, label, subtitle) in FUNCTION_COLOURS.items():
        route = ROUTE_FOR_FUNCTION[function]
        active = "nav-current" if current == route else ""
        count = counts.get(function, 0)
        rows.append(
            f'<a class="nav-row nav-function {active}" href="{route}">'
            f'<span class="fn-chip" style="background:{colour}"></span>'
            f'{escape(label)}<small> ({escape(subtitle)})</small>'
            f'<span class="nav-arrow">&#9656;</span></a>')
    rows.append('<a class="nav-row nav-external" href="/more">Files and documents <span class="ext">&#8599;</span></a>')
    rows.append(f'<a class="nav-row {"nav-current" if current == "/activity-log" else ""}" href="/activity-log">Activity log</a>')
    rows.append(f'<a class="nav-row {"nav-current" if current == "/settings" else ""}" href="/settings">Settings</a>')
    return f'<nav class="chrome-sidebar">{"".join(rows)}</nav>'


def chromify(html: str, current: str, *, counts: dict[str, int] | None = None,
             total: int = 0, today_label: str = "") -> str:
    """Wrap a renderer's output in the shared frame. The content is extracted
    from whatever the renderer produced — the chrome owns the document shell."""
    match = re.search(r"<body[^>]*>(.*)</body>", html, re.DOTALL | re.IGNORECASE)
    content = match.group(1) if match else html
    # a renderer's own doctype-level chrome is discarded: one frame owns the page
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Ihsan</title>{CSS_LINK}
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body data-page="{escape(current)}">
{top_bar(today_label)}
<div class="chrome-body">
{sidebar(current, counts, total)}
<main class="chrome-content">
{content}
</main>
</div>
<script src="/static/ihsan.js"></script>
</body></html>"""
