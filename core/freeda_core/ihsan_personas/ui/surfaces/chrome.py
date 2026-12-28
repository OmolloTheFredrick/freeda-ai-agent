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

from .icons import icon

NAVY = "#12213a"

# the function colours as the design fixes them — green, amber, blue
FUNCTION_COLOURS = {
    "investments": ("#1e7a4d", "Investments", "Investment Analyst"),
    "governance": ("#d98e04", "Governance and operations", "Chief of Staff"),
    "my-office": ("#1f5fa8", "My office", "EA"),
}

ROUTE_FOR_FUNCTION = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}

CSS_LINK = '<link rel="stylesheet" href="/static/ihsan.css">'




# page-contextual prompts — the spec's examples are the shape: a question
# the page you are on can answer, not a generic search box
SEARCH_HINTS = {
    "/": "Search or ask: When is the board meeting?",
    "/ia": "Search or ask: Which deals have stalled?",
    "/cos": "Search or ask: Is the December payroll ready?",
    "/ea": "Search or ask: What meetings clash this week?",
    "/settings": "Search or ask: When do quiet hours start?",
    "/activity-log": "Search or ask: What was corrected this week?",
    "/p/governance/companies/new-companies": "Search or ask: What stage is the new company at?",
    "/p/governance/people-and-hr/payroll": "Search or ask: Is the December payroll ready?",
    "/p/governance/board-and-committees/board-portal": "Search or ask: Who has not signed in yet?",
    "/p/investments/projects/in-pipeline": "Search or ask: Which deals have stalled?",
    "/p/my-office/travel-expenses/advances-expense-claims": "Search or ask: Which claims are missing receipts?",
}


def hint_for(current: str) -> str:
    if current in SEARCH_HINTS:
        return SEARCH_HINTS[current]
    if current.startswith("/p/"):
        return "Search or ask: anything on this page"
    return SEARCH_HINTS["/"]

def top_bar(today_label: str = "", place: str = "Nairobi", hint: str = "") -> str:
    menu_icon = icon("menu", 18)
    mic_icon = icon("mic", 14)
    upload_icon = icon("upload", 14)
    return f'''<input type="checkbox" id="nav-toggle" class="nav-toggle-cb" aria-label="Menu">
<header class="chrome-topbar">
  <label for="nav-toggle" class="nav-toggle" aria-hidden="true">{menu_icon}</label>
  <div class="brand"><span class="brand-chip">I</span><span class="brand-text">Ihsan Fund<br><small>Agent workspace</small></span></div>
  <div class="topbar-search"><input type="search" placeholder="{escape(hint) or 'Search or ask'}" data-search-or-ask="true"></div>
  <button class="btn-speak" data-speak="true">{mic_icon} Speak</button>
  <button class="btn-light" data-add-file="true">{upload_icon} Add a file</button>
  <button class="btn-light" data-record="true"><span class="rec-dot"></span> Record</button>
  <span class="date-place">{escape(today_label)}{' · ' + escape(place) if place else ''}</span>
  <span class="ceo-initials">CEO</span>
</header>'''


def sidebar(current: str, counts: dict[str, int] | None = None, total: int = 0) -> str:
    """The sidebar as the mockups draw it: the three functions as expandable
    trees, colour squares, the subpages as real links inside them. Progressive
    disclosure — the tree containing the page you are on opens; the others
    stay folded but open on click (plain <details>, no script needed)."""
    from .menu import MENU, SECTION_TITLES
    from .subpage import slugify
    counts = counts or {}
    rows = [f'<a class="nav-row {"nav-current" if current == "/" else ""}" href="/">Dashboard</a>']
    badge = f'<span class="red-count">{total}</span>' if total else ""
    rows.append(f'<a class="nav-row nav-needs" href="/">Needs you {badge}</a>')
    task_routes = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}
    for function, (colour, label, subtitle) in FUNCTION_COLOURS.items():
        in_section = current == task_routes[function] or current.startswith(f"/p/{function}/")
        opened = " open" if in_section else ""
        title = SECTION_TITLES.get(function, f"{label} ({subtitle})")
        count = counts.get(function, 0)
        sec_badge = f'<span class="red-count small">{count}</span>' if count else ""
        rows.append(
            f'<details class="nav-tree"{opened} data-function="{function}">'
            f'<summary class="nav-row nav-function">'
            f'<span class="fn-chip" style="background:{colour}"></span>'
            f'<span class="nav-label">{escape(label)}<small> ({escape(subtitle)})</small></span>'
            f'{sec_badge}</summary>')
        for entry_label, subpages in MENU[function]:
            if not subpages:
                # every entry is a page — the menu never dead-ends
                href = (task_routes[function] if entry_label.endswith("tasks")
                        else f"/p/{function}/{slugify(entry_label)}")
                active = "nav-current" if current == href else ""
                rows.append(f'<a class="nav-row nav-entry {active}" href="{href}">{escape(entry_label)}</a>')
                continue
            in_entry = (current == f"/p/{function}/{slugify(entry_label)}"
                        or any(current == f"/p/{function}/{slugify(entry_label)}/{slugify(sub)}"
                               for sub in subpages))
            entry_opened = " open" if in_entry else ""
            rows.append(f'<details class="nav-subtree"{entry_opened}>'
                        f'<summary class="nav-row nav-entry">{escape(entry_label)}'
                        f'<span class="nav-arrow">{icon("arrow-right", 11)}</span></summary>')
            for sub in subpages:
                href = f"/p/{function}/{slugify(entry_label)}/{slugify(sub)}"
                active = "nav-current" if current == href else ""
                rows.append(f'<a class="nav-row nav-sub {active}" href="{href}">{escape(sub)}</a>')
            rows.append("</details>")
        rows.append("</details>")
    rows.append('<a class="nav-row nav-external" href="/more">Files and documents <span class="ext">' + icon("external", 11) + '</span></a>')
    rows.append(f'<a class="nav-row {"nav-current" if current == "/activity-log" else ""}" href="/activity-log">Activity log</a>')
    rows.append(f'<a class="nav-row {"nav-current" if current == "/settings" else ""}" href="/settings">Settings</a>')
    rows.append('<footer class="nav-footer">'
                '<p>Backup approver: committee chair (payments: board chair)</p>'
                '<p><a href="/more">Help and tour</a></p></footer>')
    return f'<nav class="chrome-sidebar">{"".join(rows)}</nav>'




def breadcrumb(current: str) -> str:
    """The trail over every page: the workspace root, the function in its
    colour, the menu entry, the subpage. One honest line, links walk back."""
    from .menu import MENU, SECTION_TITLES
    from .subpage import slugify
    crumbs = ['<a href="/">Home</a>']
    if current in ("/ia", "/cos", "/ea"):
        names = {"/ia": "investments", "/cos": "governance", "/ea": "my-office"}
        crumbs.append(f"<span>{escape(SECTION_TITLES[names[current]])}</span>")
    elif current.startswith("/p/"):
        parts = current.strip("/").split("/")
        if len(parts) in (3, 4):
            _, function, entry_slug = parts[:3]
            sub_slug = parts[3] if len(parts) == 4 else ""
            title = SECTION_TITLES.get(function, function)
            task = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}.get(function, "/")
            crumbs.append(f'<a href="{task}">{escape(title)}</a>')
            for entry_label, subpages in MENU.get(function, []):
                if slugify(entry_label) == entry_slug:
                    if sub_slug:
                        crumbs.append(f"<span>{escape(entry_label)}</span>")
                        for sub in subpages:
                            if slugify(sub) == sub_slug:
                                crumbs.append(f"<strong>{escape(sub)}</strong>")
                    else:
                        crumbs.append(f"<strong>{escape(entry_label)}</strong>")
    elif current in ("/settings", "/activity-log", "/more"):
        crumbs.append(f"<span>{escape(current.strip('/').replace('-', ' ').title())}</span>")
    if len(crumbs) == 1:
        return ""
    return '<nav class="breadcrumbs" aria-label="breadcrumb">' + '<span class="crumb-sep">›</span>'.join(crumbs) + "</nav>"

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
{top_bar(today_label, hint=hint_for(current))}
<div class="chrome-body">
{sidebar(current, counts, total)}
<main class="chrome-content">
{breadcrumb(current)}
{content}
</main>
</div>
<script src="/static/ihsan.js"></script>
</body></html>"""
