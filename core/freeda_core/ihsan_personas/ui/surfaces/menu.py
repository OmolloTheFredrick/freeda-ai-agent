"""The menu — the shell every workspace page renders inside.

Build List §4/§9/§10/§11: organised by colour with the role in parentheses;
shared items at top (Dashboard, Needs you) and bottom (Files and documents,
Activity log, Settings). Progressive disclosure: an arrow marks items with
subpages and only the item the user is on opens them. The current page is
highlighted in its function colour. Sections fold; a folded section shows a
red dot when something inside needs the CEO; number badges count only items
that need her. At the bottom: the backup-approver line and Help and tour.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from .icons import icon

from ..design_system import FUNCTIONS, MENU_FOOTER, MENU_SHARED_BOTTOM, MENU_SHARED_TOP

# the full menu per Build List sections 9, 10 and 11 — data, so a page that
# moves or renames changes in exactly one place
MENU: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "investments": [
        ("Investment Analyst tasks", ()),
        ("Projects", ("In pipeline", "Active investments", "On hold", "Terminated")),
        ("Performance and impact", ("Business performance", "Impact", "Portfolio value")),
        ("Capital raising", ("Overview", "Prospects", "Agreements and pledges",
                             "Reporting to funders", "Fundraising documents")),
    ],
    "governance": [
        ("Chief of Staff tasks", ()),
        ("Companies", ("Overview", "New companies")),
        ("Compliance", ("Compliance calendar", "Compliance findings and actions",
                        "Policy checks", "Vetting", "Sharia reviews")),
        ("Board and committees", ("Board", "Investment committee", "Audit and risk committee",
                                  "Decisions and resolutions", "Reserved matters", "Board portal")),
        ("Registers (records of facts)", ("Deal register", "Contracts", "Assets and insurance",
                                          "Risks", "Advisors and partners", "Declarations of interest")),
        ("Policies and procedures (the rules)", ("Policies", "Procedures")),
        ("Procurement", ("Requests", "Quotes and selection", "Orders and contracts",
                         "Delivery and invoices", "Suppliers")),
        ("Group finance (after the ERP)", ("Cash and bank", "Budgets and forecasts",
                                           "Accounts and reports", "Payments to approve",
                                           "Grants to Adeso Kenya", "Audit")),
        ("Strategy and plans", ()),
        ("People and HR", ("Consultants and contracts", "Timesheets and invoices", "Recruitment",
                           "Staff and leave", "Performance and learning", "Payroll", "Exits")),
    ],
    "my-office": [
        ("Executive Assistant tasks", ()),
        ("Calendar", ("This week", "Meeting times to approve", "Protected time and rules")),
        ("Meetings and minutes", ("Upcoming meetings", "Minutes to approve", "Actions from meetings")),
        ("Board and committee meetings", ("Year planner", "In-person board meetings",
                                          "Online board meetings", "Committee quarterly meetings",
                                          "Investment committee: deal meetings")),
        ("Email", ("Needs you", "Drafts to approve", "Suspicious")),
        ("Commitments and follow-ups", ()),
        ("Contacts", ()),
        ("Travel and expenses", ("Trip requests", "Trips", "Advances and expense claims",
                                 "Travel documents", "Trip reports")),
        ("Invitations and events", ()),
        ("Communications", ("Website", "Annual report", "Media and speaking",
                            "Social media and newsletter", "Brand")),
    ],
}

SECTION_TITLES = {
    "investments": "Investments (Investment Analyst)",
    "governance": "Governance and operations (Chief of Staff)",
    "my-office": "My office (EA)",
}


@dataclass
class MenuBadges:
    """Counts of items needing the CEO, per menu entry and per function.

    Badges count only items that need the CEO — nothing else gets a number."""

    per_entry: dict[str, int] = field(default_factory=dict)   # "Calendar" -> 1
    per_function: dict[str, int] = field(default_factory=dict)  # "my-office" -> 3

    def entry_count(self, label: str) -> int:
        return self.per_entry.get(label, 0)

    def function_count(self, function: str) -> int:
        return self.per_function.get(function, 0)


def render_menu(current: str, badges: MenuBadges | None = None,
                collapsed: set[str] | None = None) -> str:
    """The sidebar as HTML. ``current`` is the label of the entry the user is
    on — only that entry's subpages render open (progressive disclosure).
    ``collapsed`` holds folded section functions; a folded section with items
    needing the CEO inside shows the red dot."""
    badges = badges or MenuBadges()
    collapsed = collapsed or set()
    parts = ['<nav class="sidebar" style="background:white">']

    parts.append('<ul class="shared-top">')
    for label in MENU_SHARED_TOP:
        parts.append(f'<li data-shared="top">{escape(label)}</li>')
    parts.append("</ul>")

    for function in ("investments", "governance", "my-office"):
        spec = FUNCTIONS[function]
        is_collapsed = function in collapsed
        dot = ""
        if is_collapsed and badges.function_count(function) > 0:
            dot = '<span class="red-dot" data-needs-ceo="true"></span>'
        parts.append(
            f'<section class="menu-section" data-function="{function}" '
            f'data-state="{"folded" if is_collapsed else "open"}" '
            f'style="border-left:4px solid {spec["colour"]}">'
            f"<h2>{escape(SECTION_TITLES[function])}{dot}</h2><ul>")
        for label, subpages in MENU[function]:
            count = badges.entry_count(label)
            badge = f'<span class="badge">{count}</span>' if count else ""
            arrow = f'<span class="arrow">{icon("arrow-right", 10)}</span>' if subpages else ""
            current_class = ' class="current"' if label == current else ""
            style = f' style="background:{spec["colour"]};color:{spec["text"]}"' if label == current else ""
            parts.append(f"<li{current_class}{style}>{arrow}{escape(label)}{badge}")
            if subpages and label == current:
                parts.append("<ul class=\"subpages\" data-state=\"open\">"
                             + "".join(f"<li>{escape(s)}</li>" for s in subpages) + "</ul>")
            parts.append("</li>")
        parts.append("</ul></section>")

    parts.append('<ul class="shared-bottom">')
    for label in MENU_SHARED_BOTTOM:
        parts.append(f'<li data-shared="bottom">{escape(label)}</li>')
    parts.append("</ul>")
    parts.append('<footer class="menu-footer">'
                 + "".join(f"<p>{escape(line)}</p>" for line in MENU_FOOTER)
                 + "</footer>")
    parts.append("</nav>")
    return "".join(parts)


def validate_menu_html(html: str) -> list[str]:
    violations: list[str] = []
    for needle in ("Dashboard", "Needs you", "Files and documents", "Activity log", "Settings",
                   "Investments (Investment Analyst)", "Governance and operations (Chief of Staff)",
                   "My office (EA)", "Backup approver: committee chair (payments: board chair)",
                   "Help and tour"):
        if needle not in html:
            violations.append(f"menu missing {needle}")
    return violations
