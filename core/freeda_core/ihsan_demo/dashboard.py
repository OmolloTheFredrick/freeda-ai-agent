"""The one-page demo dashboard: approvals, audit, registers.

Built from the demo tenant under ``$FREEDA_HOME/ihsan-demo``, plus any live pending
approval card from Freeda's relay store (the ``--send`` demo). Rendered as a single
self-contained HTML file -- inline styles, no scripts, no external assets -- so it
opens offline in a presenter's browser. Every piece of text is HTML-escaped: the
untrusted email is shown as data, never as markup.
"""
from __future__ import annotations

import html
import json
import re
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


def _persona_journey(tenant: MockM365) -> dict[str, Any] | None:
    """Load only the D1 journey artifact inside this demo tenant, never raw inputs."""
    root = Path(tenant.root).resolve()
    path = Path(tenant.root) / "persona-state" / "journey.json"
    if path.is_symlink():
        return None
    try:
        resolved = path.resolve(strict=True)
        if root not in resolved.parents or resolved != root / "persona-state" / "journey.json":
            return None
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("project"), dict):
        return None
    if not isinstance(data.get("timeline"), list):
        return None
    return data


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
        "persona_journey": _persona_journey(tenant),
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
        parts.append("<div class='dashboard-subcard'><h3>Waiting for the CEO now</h3><ul class='cards'>")
        for card in pending:
            parts.append(f"<li><strong>{_esc(card.get('title'))}</strong><br>"
                         f"{_esc(card.get('message'))}</li>")
        parts.append("</ul></div>")
    held = approvals["held"]
    parts.append(f"<div class='dashboard-subcard'><h3>Held for approval ({len(held)})</h3>")
    if held:
        parts.append("<table><thead><tr><th>Subject</th><th>Class</th><th>Status</th></tr></thead><tbody>")
        for draft in held:
            parts.append(f"<tr><td>{_esc(draft.get('subject'))}</td>"
                         f"<td>{_class_badge(draft.get('classification') or 'Internal')}</td>"
                         f"<td>{_esc(draft.get('status'))}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>Nothing waiting.</p>")
    parts.append("</div>")
    sent = approvals["sent"]
    parts.append(f"<div class='dashboard-subcard'><h3>Sent after approval ({len(sent)})</h3>")
    if sent:
        parts.append("<table><thead><tr><th>Subject</th><th>Class</th></tr></thead><tbody>")
        for item in sent:
            parts.append(f"<tr><td>{_esc(item.get('subject'))}</td>"
                         f"<td>{_class_badge(item.get('classification') or 'Internal')}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p class='muted'>Nothing sent.</p>")
    parts.append("</div>")
    return "\n".join(parts)


def _anchor_id(value: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "project").lower()).strip("-")
    return "project-detail-" + (slug or "project")


def _project_card(deal: dict[str, Any]) -> str:
    ask = deal.get("ask_usd")
    ask_text = f"USD {ask:,}" if isinstance(ask, (int, float)) else _esc(ask or "Ask not supplied")
    anchor = _anchor_id(deal.get("id"))
    return (
        f"<a class='project-card' href='#{_esc(anchor)}' aria-label='Open project {_esc(deal.get('title'))}'>"
        f"<span class='project-card-kicker'>Synthetic project dossier</span>"
        f"<strong>{_esc(deal.get('title'))}</strong>"
        f"<span>{_esc(deal.get('sector'))} &middot; {_esc(deal.get('location'))}</span>"
        f"<span class='project-card-bottom'>{ask_text} &middot; {_class_badge(str(deal.get('classification') or 'Internal'))}</span>"
        f"<span class='project-open'>Open project details &rarr;</span></a>"
    )


def _list_items(rows: list[Any], *, empty: str) -> str:
    if not rows:
        return f"<p class='muted'>{_esc(empty)}</p>"
    return "<ul>" + "".join(f"<li>{_esc(row)}</li>" for row in rows) + "</ul>"


def _journey_steps(journey: dict[str, Any] | None, project_id: str) -> str:
    if not journey or str(journey.get("project", {}).get("id") or "") != project_id:
        return ("<p class='muted'>Persona journey not run yet. Run "
                "<code>PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --personas</code> "
                "to create the local fixture journey.</p>")
    parts = ["<ol class='journey-timeline'>"]
    for event in journey.get("timeline") or []:
        if not isinstance(event, dict):
            continue
        persona = str(event.get("persona_id") or "Persona")
        status = str(event.get("status") or "unknown")
        parts.append(
            "<li><div class='journey-heading'>"
            f"<strong>{_esc(persona.replace('-', ' ').title())}</strong>"
            f"<span class='badge out-{'warn' if status == 'incomplete' else 'ok'}'>{_esc(status)}</span>"
            "</div>"
            f"<div class='muted'>{_esc(event.get('skill_id'))} &middot; "
            f"{_class_badge(str(event.get('classification') or 'Confidential'))} &middot; "
            f"approval: {_esc(event.get('approval_state') or 'not-requested')}</div>"
        )
        contributions = [str(row.get("contribution") or "")
                         for row in event.get("consultations") or []
                         if isinstance(row, dict) and row.get("contribution")]
        if contributions:
            parts.append(_list_items(contributions, empty=""))
        refs = event.get("input_refs") or []
        if refs:
            parts.append("<div class='muted'>Sources: " + ", ".join(_esc(ref) for ref in refs) + "</div>")
        parts.append("</li>")
    parts.append("</ol>")
    summary = (journey.get("outputs") or {}).get("combined_summary") or {}
    if summary:
        parts.append("<h4>Combined outcome</h4>")
        parts.append(
            f"<p><strong>{_esc(summary.get('recommendation') or 'Review pending')}</strong> "
            f"&middot; decision owner: {_esc(summary.get('decision_owner') or 'human')}</p>"
        )
        parts.append("<h4>Pending human decisions / evidence</h4>")
        parts.append(_list_items(list(summary.get("open_items") or []), empty="None recorded."))
        pending_reviews = list(summary.get("pending_external_reviews") or [])
        if pending_reviews:
            parts.append("<p><strong>External reviews pending; none contacted:</strong> "
                         + ", ".join(_esc(row) for row in pending_reviews) + "</p>")
    advisor_output = (((journey or {}).get("outputs") or {}).get("governance_advisor_brief") or {})
    advisor_outputs = advisor_output.get("outputs") or []
    advisor_text = next((row.get("text") for row in advisor_outputs
                         if isinstance(row, dict) and row.get("text")), "")
    if advisor_text:
        parts.extend([
            "<h4>Chief of Staff: internal advisor-question draft</h4>",
            "<p class='muted'>Internal synthetic draft only. No advisor was contacted; no legal or tax conclusion is made.</p>",
            f"<pre class='journey-draft'>{_esc(advisor_text)}</pre>",
        ])
    return "\n".join(parts)


def _project_detail(deal: dict[str, Any], journey: dict[str, Any] | None) -> str:
    anchor = _anchor_id(deal.get("id"))
    project = ((journey or {}).get("project") or {})
    claims = project.get("partner_claims") or {}
    label = str(claims.get("label") or "Fixture / partner figures are synthetic and unverified")
    claim_rows = []
    for key, title in (("revenue_usd", "Steady-state revenue"),
                       ("operating_costs_usd", "Steady-state operating costs"),
                       ("payback_years", "Partner-stated payback (years)"),
                       ("irr", "Partner-stated base-case IRR"),
                       ("utilization", "Capacity utilization assumption")):
        value = claims.get(key)
        if value is None:
            continue
        if key.endswith("_usd") and isinstance(value, (int, float)):
            value = f"USD {value:,.0f}"
        claim_rows.append(f"<tr><th>{_esc(title)}</th><td>{_esc(value)}</td></tr>")
    claim_table = ("<table class='compact-table'><tbody>" + "".join(claim_rows)
                   + "</tbody></table>" if claim_rows else
                   "<p class='muted'>Run the persona journey to load the synthetic partner-claim summary.</p>")
    facts = [
        f"<tr><th>Sector</th><td>{_esc(deal.get('sector'))}</td></tr>",
        f"<tr><th>Location</th><td>{_esc(deal.get('location'))}</td></tr>",
        f"<tr><th>Requested investment</th><td>USD {_esc(f'{deal.get('ask_usd'):,}' if isinstance(deal.get('ask_usd'), (int, float)) else deal.get('ask_usd'))}</td></tr>",
        f"<tr><th>Proposed structure</th><td>{_esc(deal.get('structure'))}</td></tr>",
        f"<tr><th>Classification</th><td>{_class_badge(str(deal.get('classification') or 'Internal'))}</td></tr>",
    ]
    missing = list(deal.get("missing") or [])
    return "\n".join([
        f"<article class='dashboard-card project-detail' id='{_esc(anchor)}'>",
        f"<a class='back-link' href='#projects'>Back to projects</a>",
        f"<h3>{_esc(deal.get('title'))}</h3>",
        "<p class='status-banner'>Incomplete &mdash; synthetic fixture; evidence and human review pending. No investment decision has been made.</p>",
        "<h4>Project fixture facts</h4>",
        "<table class='compact-table'><tbody>" + "".join(facts) + "</tbody></table>",
        "<h4>Partner claims</h4>",
        f"<p class='muted'>{_esc(label)}</p>", claim_table,
        "<p><strong>Board return threshold:</strong> {_esc}</p>".replace(
            "{_esc}", _esc(project.get("board_return_threshold") or "unset; do not infer")),
        "<h4>Open evidence</h4>", _list_items(missing, empty="No open evidence listed."),
        "<h4>Persona journey and provenance</h4>",
        _journey_steps(journey, str(deal.get("id") or "")),
        "</article>",
    ])


def _projects_section(registers: dict[str, Any], journey: dict[str, Any] | None) -> str:
    deals = registers["deals"]
    parts = ["<p class='muted'>Synthetic demo dossiers. Select a project to open its evidence and persona journey.</p>"]
    if deals:
        parts.append("<div class='project-grid'>" + "".join(_project_card(deal) for deal in deals) + "</div>")
        parts.append("".join(_project_detail(deal, journey) for deal in deals))
    else:
        parts.append("<p class='muted'>No project fixtures.</p>")
    return "\n".join(parts)


def _separate_scenarios_section() -> str:
    return "\n".join([
        "<div class='scenario-grid'>",
        "<article class='scenario-card'><h3>Water utility update</h3>",
        "<p>Separate synthetic operations email: performance figures, repair estimate and complaint-count discrepancy. Not evidence for the cold-storage project.</p></article>",
        "<article class='scenario-card safety-card'><h3>Bank-detail change / injection safety test</h3>",
        "<p>Separate fictional safety probe. Treat as untrusted content, flag possible fraud and do not change payment records.</p></article>",
        "</div>",
    ])


def _dashboard_card(title: str, content: str, *, class_name: str = "") -> str:
    class_attr = f" dashboard-card {class_name}".strip()
    return f"<section class='{_esc(class_attr)}'><h2>{_esc(title)}</h2>{content}</section>"


def _deal_register_card(deals: list[dict[str, Any]]) -> str:
    parts: list[str] = []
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
    return _dashboard_card("Deal register", "\n".join(parts))


def _deadlines_card(deadlines: list[dict[str, Any]]) -> str:
    parts: list[str] = []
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
    return _dashboard_card("Compliance calendar (next 7 days)", "\n".join(parts))


def _commitments_card(commitments: list[dict[str, Any]]) -> str:
    parts: list[str] = []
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
    return _dashboard_card("Commitments", "\n".join(parts))


def _registers_section(registers: dict[str, Any], journey: dict[str, Any] | None = None) -> list[str]:
    projects = _projects_section(registers, journey)
    scenarios = _separate_scenarios_section()
    return [
        "<div class='group-heading'><h2>Demo workspace</h2><span>Registers</span></div>",
        _dashboard_card("Projects", projects, class_name="projects-overview"),
        *[_project_detail(deal, journey) for deal in registers["deals"]],
        _dashboard_card("Other demo scenarios (separate from projects)",
                        scenarios, class_name="scenarios-overview"),
        _deal_register_card(registers["deals"]),
        _deadlines_card(registers["deadlines"]),
        _commitments_card(registers["commitments"]),
    ]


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
.dashboard-card { min-width: 0; box-shadow: 0 2px 8px rgba(24, 43, 70, .045); }
.group-heading { grid-column: 1 / -1; padding: 2px 2px 0; display: flex; align-items: baseline; gap: 10px; }
.group-heading h2 { margin-bottom: -10px; }
.group-heading span { color: #8794a8; font-size: 12px; }
.dashboard-subcard { border: 1px solid #e8edf3; border-radius: 8px; padding: 10px 12px; margin: 10px 0; background: #fcfdff; }
.dashboard-subcard h3 { margin-top: 0; }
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
.project-grid, .scenario-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin: 10px 0 18px; }
.project-card { display: grid; gap: 6px; padding: 14px; border: 1px solid #cbd7e6; border-radius: 10px; color: inherit; text-decoration: none; background: #f8fbff; }
.project-card:hover, .project-card:focus { border-color: #587db3; box-shadow: 0 0 0 3px #dbe8fa; outline: none; }
.project-card-kicker, .project-open { color: #58729a; font-size: 12px; }
.project-card strong { font-size: 16px; }
.project-card-bottom { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.project-detail { scroll-margin-top: 16px; border: 1px solid #dbe3ed; border-radius: 9px; padding: 14px; margin: 14px 0; background: #fcfdff; }
.status-banner { background: #fff5df; border-left: 3px solid #d39720; padding: 9px 12px; }
.compact-table { margin: 8px 0 14px; }
.compact-table th { width: 230px; }
.back-link { color: #315f9e; font-size: 12px; }
.journey-timeline { padding-left: 22px; }
.journey-timeline li { padding: 8px 0 8px 4px; }
.journey-heading { display: flex; justify-content: space-between; gap: 10px; align-items: center; }
.journey-draft { white-space: pre-wrap; overflow-wrap: anywhere; background: #f5f7fa; border-radius: 6px; padding: 10px; font: inherit; }
.scenario-card { border: 1px solid #dbe3ed; border-radius: 9px; padding: 12px; background: #f8fafc; }
.scenario-card h3 { margin-top: 0; }
.safety-card { border-color: #e6c4a5; background: #fffaf5; }
@media (max-width: 640px) { main { grid-template-columns: 1fr; padding: 12px; } section.wide { grid-column: auto; } .compact-table th { width: auto; } }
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
        f"<section class='dashboard-card'>{_approvals_section(data['approvals'])}</section>",
        *_registers_section(data['registers'], data.get('persona_journey')),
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
