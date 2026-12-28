"""The vetting surface — W8.4.

Build List §10: checks on every person and organisation before Ihsan works
with them or pays them — each category with its own check list. Repeated
every year, or sooner if an owner or bank account changes. No vetting, no
payment. A vendor whose business may not be sharia-compliant is referred to
Sharia reviews. The surface shows state; the kernel (payments.py) owns what
validity means.
"""
from __future__ import annotations

from datetime import date
from html import escape

from ...payments import VETTING_CHECKS, VettingRecord

CATEGORIES = tuple(VETTING_CHECKS.keys())


def render_vetting_card(record: VettingRecord, today: date) -> str:
    valid = record.is_valid(today)
    missing = record.missing_checks()
    required = VETTING_CHECKS.get(record.kind, ())
    checks = "".join(
        f'<li data-check="{escape(c)}" data-passed="{str(c in record.checks_passed).lower()}">'
        f'{escape(c)}</li>'
        for c in required)
    renewed_by = record.cleared_on.replace(year=record.cleared_on.year + 1).isoformat()
    invalidated = (f'<p class="invalidated" data-critical="true">invalidated — {escape(record.invalidated_reason)}; '
                   "vetting must be redone before any payment</p>"
                   if record.invalidated_reason else "")
    return (f'<article class="vetting-card" data-entity="{escape(record.entity)}" '
            f'data-valid="{str(valid).lower()}" data-kind="{escape(record.kind)}">'
            f'<h3>{escape(record.entity)}</h3>'
            f'<p class="kind">{escape(record.kind)}</p>'
            f'<ul class="checks">{checks}</ul>'
            f'<p class="renewal">renew vetting by {renewed_by}</p>'
            f"{invalidated}"
            + ("" if valid else '<p class="not-valid">not cleared — no vetting, no payment</p>')
            + "</article>")


def render_vetting_page(records: list[VettingRecord], today: date) -> str:
    cards = "".join(render_vetting_card(r, today) for r in records)
    return f"""<!doctype html>
<html><head><title>Ihsan — Vetting</title></head>
<body data-surface="vetting">
<header><h1>Vetting</h1>
<p>Checks on every person and organisation before Ihsan works with them or pays them.
Repeated every year, or sooner if an owner or bank account changes. No vetting, no payment.</p></header>
<main>{cards}</main>
</body></html>"""


def validate_vetting_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="vetting"' not in html:
        violations.append("not the vetting page")
    if "No vetting, no payment" not in html:
        violations.append("the rule the page exists for is missing")
    return violations
