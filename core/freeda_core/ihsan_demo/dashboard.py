"""The one-page demo dashboard: approvals, audit, registers.

Built from the demo tenant under ``$FREEDA_HOME/ihsan-demo``, plus any live pending
approval card from Freeda's relay store (the ``--send`` demo). Rendered as a single
self-contained HTML file -- inline styles, no scripts, no external assets -- so it
opens offline in a presenter's browser. Every piece of text is HTML-escaped: the
untrusted email is shown as data, never as markup.
"""
from __future__ import annotations

import html
import time
from pathlib import Path
from typing import Any, Optional

from .. import paths
from . import fixtures
from .audit import outcome_code, outcome_phrase
from .m365 import MockM365
from .live import build_tenant

BANNER = fixtures.BANNER

#: classification -> badge class
_CLASS_BADGE = {"Public": "public", "Internal": "internal",
                "Confidential": "confidential", "Restricted": "restricted"}
#: outcome code -> badge class
_OUTCOME_BADGE = {"done": "ok", "approved": "ok", "held": "warn", "declined": "bad",
                  "refused": "bad", "ignored": "muted", "blocked": "bad"}


def _pending_cards(tenant: MockM365) -> list[dict[str, Any]]:
    """Live demo cards waiting for the desktop (best-effort; never raises)."""
    try:
        from freeda_app.runtime import approval_relay

        cards = approval_relay.pending_for(approval_relay.SURFACE_DESKTOP)
    except Exception:  # noqa: BLE001 - the dashboard must render without the app
        return []
    return [card for card in cards if str(card.get("kind") or "") == "ihsan_demo"]


def _deal_row(deal: dict[str, Any]) -> dict[str, Any]:
    missing = list(deal.get("missing") or [])
    return {"id": str(deal.get("id") or ""), "title": deal.get("title"),
            "sector": deal.get("sector"), "location": deal.get("location"),
            "ask_usd": deal.get("ask_usd"), "structure": deal.get("structure"),
            "classification": deal.get("classification") or "Internal",
            "missing": missing,
            "recommendation": ("Park until the missing items are verified"
                               if missing else "Proceed")}


def collect(tenant: Optional[MockM365] = None) -> dict[str, Any]:
    """Gather the dashboard data from the demo tenant and the log."""
    tenant = tenant or build_tenant()
    held = sorted((tenant.drafts() or {}).values(), key=lambda d: str(d.get("mail_id")))
    sent = sorted((tenant.sent() or {}).values(), key=lambda d: str(d.get("mail_id")))
    return {
        "banner": BANNER,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "approvals": {"pending": _pending_cards(tenant), "held": held, "sent": sent},
        "registers": {"deals": [_deal_row(deal) for deal in tenant.documents()],
                      "deadlines": list(tenant.deadlines() or []),
                      "commitments": list(tenant.commitments() or [])},
        "audit": list(fixtures.read_audit()),
    }


# ------------------------------------------------------------------- rendering
def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _class_badge(label: str) -> str:
    cls = _CLASS_BADGE.get(str(label), "internal")
    return f'<span class="badge cls-{cls}">{_esc(label)}</span>'


def _outcome_badge(row: dict[str, Any]) -> str:
    code = outcome_code(row)
    cls = _OUTCOME_BADGE.get(code, "muted")
    return f'<span class="badge out-{cls}">{_esc(outcome_phrase(row))}</span>'


def _approvals_section(approvals: dict[str, Any]) -> str:
    parts = ["<h2>Approvals</h2>"]
    pending = approvals["pending"]
    if pending:
        parts.append("<h3>Waiting for the CEO now</h3><ul class='cards'>")
        for card in pending:
            parts.append(f"<li><strong>{_esc(card.get('title'))}</strong><br>"
                         f"{_esc(card.get('message'))}</li>")
        parts.append("</ul>")
    held = approvals["held"]
    parts.append(f"<h3>Held for approval ({len(held)})</h3>")
    if held:
        parts.append("<table><thead><tr><th>Subject</th><th>Class</th><th>Status</th></tr></thead><tbody>")
        for draft in held:
            parts.append(f"<tr><td>{_esc(draft.get('subject'))}</td>"
                         f"<td>{_class_badge(draft.get('classification') or 'Internal')}</td>"
                         f"<td>{_esc(draft.get('status'))}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>Nothing waiting.</p>")
    sent = approvals["sent"]
    parts.append(f"<h3>Sent after approval ({len(sent)})</h3>")
    if sent:
        parts.append("<table><thead><tr><th>Subject</th><th>Class</th></tr></thead><tbody>")
        for item in sent:
            parts.append(f"<tr><td>{_esc(item.get('subject'))}</td>"
                         f"<td>{_class_badge(item.get('classification') or 'Internal')}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>Nothing sent.</p>")
    return "\n".join(parts)


def _registers_section(registers: dict[str, Any]) -> str:
    parts = ["<h2>Registers</h2>", "<h3>Deal register</h3>"]
    deals = registers["deals"]
    if deals:
        parts.append("<table><thead><tr><th>Deal</th><th>Ask (USD)</th><th>Class</th>"
                     "<th>Recommendation</th></tr></thead><tbody>")
        for deal in deals:
            ask = deal.get("ask_usd")
            ask_text = f"{ask:,}" if isinstance(ask, int) else _esc(ask)
            parts.append(f"<tr><td>{_esc(deal.get('title'))}<br>"
                         f"<span class='muted'>{_esc(deal.get('sector'))} &middot; "
                         f"{_esc(deal.get('location'))}</span></td>"
                         f"<td>{ask_text}</td>"
                         f"<td>{_class_badge(deal.get('classification'))}</td>"
                         f"<td>{_esc(deal.get('recommendation'))}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>No deals.</p>")
    deadlines = registers["deadlines"]
    parts.append("<h3>Compliance calendar (next 7 days)</h3>")
    if deadlines:
        parts.append("<table><thead><tr><th>Filing</th><th>Owner</th><th>Due</th>"
                     "<th>Days left</th></tr></thead><tbody>")
        for row in deadlines:
            parts.append(f"<tr><td>{_esc(row.get('title'))}</td>"
                         f"<td>{_esc(row.get('owner'))}</td><td>{_esc(row.get('due'))}</td>"
                         f"<td>{_esc(row.get('days_left'))}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>Nothing due.</p>")
    commitments = registers["commitments"]
    parts.append("<h3>Commitments</h3>")
    if commitments:
        parts.append("<table><thead><tr><th>Owner</th><th>What</th><th>Due</th>"
                     "<th>Status</th></tr></thead><tbody>")
        for row in commitments:
            status = str(row.get("status") or "")
            cls = "warn" if status == "overdue" else "muted"
            parts.append(f"<tr><td>{_esc(row.get('owner'))}</td><td>{_esc(row.get('what'))}</td>"
                         f"<td>{_esc(row.get('due'))}</td>"
                         f"<td><span class='badge out-{cls}'>{_esc(status)}</span></td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>No commitments.</p>")
    return "\n".join(parts)


def _audit_section(rows: list[dict[str, Any]]) -> str:
    parts = [f"<h2>Audit trail ({len(rows)} entr{'y' if len(rows) == 1 else 'ies'})</h2>",
             "<table><thead><tr><th>When</th><th>Who</th><th>Action</th>"
             "<th>Outcome</th><th>Detail</th></tr></thead><tbody>"]
    for row in rows:
        who = row.get("approver") or row.get("actor") or ""
        detail = str(row.get("reason") or "")
        label = str(row.get("classification") or "")
        detail_cell = (_class_badge(label) + " " + _esc(detail)) if label else _esc(detail)
        parts.append(f"<tr><td class='muted'>{_esc(row.get('ts'))}</td><td>{_esc(who)}</td>"
                     f"<td>{_esc(row.get('action'))}</td><td>{_outcome_badge(row)}</td>"
                     f"<td>{detail_cell}</td></tr>")
    parts.append("</tbody></table>")
    return "\n".join(parts)


_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.5 -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
       background: #f4f6f9; color: #1c2430; }
header { background: #16233a; color: #f7f9fc; padding: 20px 28px; }
header h1 { margin: 0 0 4px; font-size: 20px; }
header .banner { color: #ffd479; font-weight: 600; }
header .meta { color: #9fb0c7; font-size: 12px; margin-top: 6px; }
main { padding: 20px 28px 40px; display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
section { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px 18px; }
section.wide { grid-column: 1 / -1; }
h2 { margin: 0 0 12px; font-size: 15px; letter-spacing: .02em; text-transform: uppercase; color: #45556e; }
h3 { margin: 14px 0 6px; font-size: 13px; color: #2b3850; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #eef2f7; vertical-align: top; }
th { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #7a89a0; }
.muted { color: #8794a8; }
.cards { list-style: none; margin: 0; padding: 0; }
.cards li { border: 1px solid #f0c36d; background: #fffaf0; border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.cls-public { background: #eceff3; color: #5b6779; }
.cls-internal { background: #e3edff; color: #24509a; }
.cls-confidential { background: #fff1d6; color: #9a6a00; }
.cls-restricted { background: #ffe0e0; color: #a01818; }
.out-ok { background: #e2f6e8; color: #1d7a3d; }
.out-warn { background: #fff1d6; color: #9a6a00; }
.out-bad { background: #ffe0e0; color: #a01818; }
.out-muted { background: #eceff3; color: #5b6779; }
"""


def render_html(data: dict[str, Any]) -> str:
    """A complete, self-contained HTML dashboard for ``data``."""
    from .writer import describe as writer_status

    body = "\n".join([
        "<header>",
        "<h1>Ihsan Fund - Agent dashboard</h1>",
        f"<div class='banner'>{_esc(data.get('banner'))}</div>",
        f"<div class='meta'>Generated {_esc(data.get('generated_at'))} &middot; "
        f"Drafting: {_esc(writer_status())}</div>",
        "</header>",
        "<main>",
        f"<section>{_approvals_section(data['approvals'])}</section>",
        f"<section>{_registers_section(data['registers'])}</section>",
        f"<section class='wide'>{_audit_section(data['audit'])}</section>",
        "</main>",
    ])
    return ("<!doctype html>\n<html lang='en'>\n<head>\n<meta charset='utf-8'>\n"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>\n"
            "<title>Ihsan Fund - Agent dashboard</title>\n"
            f"<style>{_STYLE}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n")


def default_path() -> Path:
    return fixtures.demo_root() / "dashboard.html"


def write(tenant: Optional[MockM365] = None, *, target: Optional[Path] = None) -> str:
    """Render and write the dashboard, and return its path (0600, under the demo root)."""
    out = Path(target) if target is not None else default_path()
    paths.ensure_private_dir(out.parent)
    paths.write_private(out, render_html(collect(tenant)))
    return str(out)


def open_in_browser(target: Optional[str] = None) -> bool:
    """Open the dashboard in the default browser (a live step; the presenter's choice)."""
    import webbrowser

    location = target or write()
    return bool(webbrowser.open(f"file://{Path(location).resolve()}"))
