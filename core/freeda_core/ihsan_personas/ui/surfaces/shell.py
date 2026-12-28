"""The one-app shell — W1.1.

Build List §4/§12: one Ihsan app with two views — the agent workspace (the
CEO) and the board portal (members) — sharing one list, one design system,
one audit trail. This module composes pages: it wraps any workspace page in
the shared shell (top bar + menu) and any portal page in the portal shell.
The two shells share nothing visible: the workspace shell carries Speak and
the menu; the portal shell carries neither — a member must never see the
agent's machinery, and the composition is where that separation is enforced.
"""
from __future__ import annotations

from html import escape

from ...scan_cycle import ScanResult
from .menu import MenuBadges, render_menu
from .portal import PORTAL_MENU, PORTAL_NAVY

TOP_BAR_ELEMENTS = ("search-or-ask", "speak", "add-file", "record", "date-and-place", "ceo-initials")


def compose_workspace_page(scan: ScanResult, page_html: str, *, current_page: str,
                           page_title: str) -> str:
    """A workspace page inside the shell: top bar, the menu in the sidebar,
    the page content in the main region. The page itself is rendered by its
    own module — the shell never reaches inside it."""
    top_bar = "".join(f'<span data-element="{escape(e)}"></span>' for e in TOP_BAR_ELEMENTS)
    badges = MenuBadges(per_function={
        function: scan.counts.get(function, {}).get("needs-ceo", 0)
        for function in ("investments", "governance", "my-office")})
    menu = render_menu(current_page, badges)
    return f"""<!doctype html>
<html><head><title>Ihsan — {escape(page_title)}</title></head>
<body data-shell="workspace">
<div class="top-bar">{top_bar}</div>
<div class="shell-body">
<nav class="sidebar">{menu}</nav>
<main class="page" data-page="{escape(current_page)}">{page_html}</main>
</div>
</body></html>"""


def compose_portal_page(member_name: str, page_html: str, *, unread_messages: int = 0) -> str:
    """A portal page inside the portal shell. Navy. No Speak, no agent menu,
    no scan machinery — by construction, not by convention."""
    menu = "".join(
        f'<li data-entry="{escape(e)}">{escape(e)}'
        + (f' <span class="unread">{unread_messages}</span>' if e == "Messages" and unread_messages else "")
        + "</li>" for e in PORTAL_MENU)
    return f"""<!doctype html>
<html><head><title>Ihsan board portal</title></head>
<body data-shell="board-portal" style="--portal-colour:{PORTAL_NAVY}">
<nav class="portal-menu"><ul>{menu}</ul></nav>
<main class="page">{page_html}</main>
</body></html>"""


def validate_shell_html(html: str, *, shell: str) -> list[str]:
    violations: list[str] = []
    if f'data-shell="{shell}"' not in html:
        violations.append(f"not the {shell} shell")
    if shell == "workspace":
        for element in TOP_BAR_ELEMENTS:
            if f'data-element="{element}"' not in html:
                violations.append(f"top bar missing {element}")
        if 'class="sidebar"' not in html:
            violations.append("the workspace shell carries the menu sidebar")
    if shell == "board-portal":
        for forbidden in ('data-element="speak"', "Speak", 'class="sidebar"', "Needs you"):
            if forbidden in html:
                violations.append(f"the portal never shows workspace machinery: found '{forbidden}'")
    return violations
