"""The generic subpage renderer — one honest page for every handler output.

Seventy-five subpages are enumerated in the menu. Hand-writing seventy-five
shells would produce seventy-five variations on the same invariants; the
spec's actual requirements are uniform: the classification is visible,
escalations arrive as a banner rather than hiding in the data, drafts are
marked as drafts and route to approval, and nothing on any page sends,
signs, releases or deletes. One renderer that keeps those rules for every
output type is worth more than volume — and the volume reads consistently
because of it.
"""
from __future__ import annotations

from html import escape

# output types the renderer knows — anything else is a bug, not a fallback
KNOWN_TYPES = ("report", "table", "tracker", "index", "checklist", "draft-document",
               "draft-batch", "approval-batch", "register-update", "answer", "plan",
               "evidence-pack", "referral-batch", "state", "rating", "workbook", "alerts")

# markup that must never appear on a subpage — the invariant list, enforced
FORBIDDEN = ('data-action="send"', 'data-action="release"', 'data-action="sign"',
             'data-action="delete"', 'data-action="approve-all"')


def render_subpage(title: str, outputs: list[dict], *, escalations: list | None = None) -> str:
    """Render one subpage from handler outputs. Pure state-to-HTML."""
    parts = [f'<main class="subpage" data-page="{escape(title.lower().replace(" ", "-"))}">',
             f"<h1>{escape(title)}</h1>"]
    escalations = escalations or []
    if escalations:
        items = "".join(f'<li class="escalation" data-code="{escape(str(e.get("code", "")))}">'
                        f"{escape(str(e.get('code', 'escalation')))}</li>" for e in escalations)
        parts.append(f'<section class="escalation-banner"><h2>Escalated</h2><ul>{items}</ul></section>')
    for output in outputs:
        otype = str(output.get("type", ""))
        if otype not in KNOWN_TYPES:
            raise ValueError(f"unknown output type '{otype}' — extend the renderer deliberately")
        classification = escape(str(output.get("classification", "")))
        parts.append(f'<section class="output output-{otype}" data-classification="{classification}">')
        parts.append(f'<h2>{escape(str(output.get("name", otype)))}'
                     f'<span class="classification">{classification}</span></h2>')
        if otype.startswith("draft"):
            parts.append('<p class="draft-mark">Draft — waits for approval.</p>')
        note = output.get("note")
        if note:
            parts.append(f'<p class="rule-note">{escape(str(note))}</p>')
        if output.get("text"):
            parts.append(f'<div class="body">{escape(str(output["text"]))}</div>')
        for key in ("rows", "actions", "documents", "members", "entries", "checklist",
                    "payments", "quotes", "reports", "steps", "deals", "gifts", "referrals"):
            rows = output.get(key)
            if isinstance(rows, list) and rows:
                items = "".join(f"<li>{escape(str(row))}</li>" for row in rows[:50])
                parts.append(f'<ul class="rows" data-key="{escape(key)}">{items}</ul>')
        parts.append("</section>")
    parts.append("</main>")
    return "\n".join(parts)


def validate_subpage_html(html: str) -> list[str]:
    """The invariants as executable checks — a page that breaks them does not ship."""
    errors = []
    for forbidden in FORBIDDEN:
        if forbidden in html:
            errors.append(f"forbidden markup present: {forbidden}")
    if "classification" not in html:
        errors.append("outputs must carry their classification visibly")
    if "<main" not in html:
        errors.append("a subpage is one main element")
    return errors


# ---- routing: every menu subpage is a reachable, honest page ----------------

def slugify(label: str) -> str:
    return (label.lower().replace(" and ", " ").replace("(", "").replace(")", "")
            .replace(":", "").replace("/", " ").replace(",", "")
            .strip().replace("  ", " ").replace(" ", "-"))


def subpage_registry() -> dict[str, dict]:
    """Every routable subpage from the menu data — one source, no drift.
    Keys are /p/<function>/<entry>[/<sub>] paths."""
    from .menu import MENU
    routes: dict[str, dict] = {}
    entry_routes = {"investments": "/ia", "governance": "/cos", "my-office": "/ea"}
    for function, entries in MENU.items():
        for label, subpages in entries:
            if not subpages:
                # single pages: the tasks entries have their own routes; the rest
                # are honest pages in their own right — the menu never dead-ends
                if not label.endswith("tasks"):
                    path = f"/p/{function}/{slugify(label)}"
                    routes[path] = {"function": function, "entry": label, "subpage": ""}
                continue
            for sub in subpages:
                path = f"/p/{function}/{slugify(label)}/{slugify(sub)}"
                routes[path] = {"function": function, "entry": label, "subpage": sub}
    return routes


def render_subpage_frame(function: str, entry: str, subpage: str, items: list,
                         content_html: str = "", primary_action: str = "") -> str:
    """The honest frame for a subpage the demo has no deep data for: the page
    exists, carries its function colour and its place in the menu, shows any
    real items in its area, and says plainly what it is — a shell that the
    live data will fill, not a fake dashboard."""
    from .itemrow import render_item_row
    import datetime as _dt
    rows = "".join(render_item_row(i, _dt.date.today()) for i in items)
    listing = (f'<ul class="subpage-items">{rows}</ul>' if rows
               else '<p class="empty-note">Nothing here yet — this page fills from live data, not from fixture theatre.</p>')
    return (f'<main class="subpage" data-function="{escape(function)}" data-entry="{escape(entry)}">'
            f'<header class="band" data-function="{escape(function)}">'
            f'<span class="where">{escape(entry)}</span><h1>{escape(subpage)}</h1>'
            f'<a href="#what">What is this?</a>'
            + (f'<button class="btn-primary" data-primary="{escape(primary_action)}">'
               f'{escape(primary_action)}</button>' if primary_action else '')
            + '</header>'
            f'{content_html}'
            f'{listing}'
            f"</main>")
