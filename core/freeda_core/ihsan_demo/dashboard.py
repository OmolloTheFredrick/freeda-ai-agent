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
    if not isinstance(data, dict) or not (
            isinstance(data.get("project"), dict) or isinstance(data.get("projects"), list)):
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
    label = {
        "done": "Completed",
        "approved": "Approved and sent",
        "held": "Waiting for approval",
        "declined": "Kept as a draft",
        "refused": "Not allowed",
        "ignored": "Ignored safely",
        "blocked": "Blocked for safety",
    }.get(code, outcome_phrase(row))
    return f'<span class="badge out-{cls}">{_esc(label)}</span>'


def _approvals_section(approvals: dict[str, Any]) -> str:
    pending = approvals["pending"]
    parts = ["<h2>Messages needing a decision</h2>"]
    if pending:
        parts.append("<div class='dashboard-subcard'><h3>Waiting for approval</h3><ul class='cards'>")
        for card in pending:
            parts.append(f"<li><strong>{_esc(card.get('title'))}</strong><br>"
                         f"{_esc(card.get('message'))}</li>")
        parts.append("</ul></div>")
    held = approvals["held"]
    parts.append(f"<div class='dashboard-subcard'><h3>Drafts being held ({len(held)})</h3>")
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


def _list_items(rows: list[Any], *, empty: str) -> str:
    if not rows:
        return f"<p class='muted'>{_esc(empty)}</p>"
    return "<ul>" + "".join(f"<li>{_esc(row)}</li>" for row in rows) + "</ul>"


def _journey_project(journey: dict[str, Any] | None, project_id: str) -> dict[str, Any]:
    if not journey:
        return {}
    projects = journey.get("projects") or [journey.get("project") or {}]
    return next((row for row in projects if isinstance(row, dict)
                 and str(row.get("id") or "") == project_id), {})


def _journey_steps(journey: dict[str, Any] | None, project_id: str) -> str:
    project = _journey_project(journey, project_id)
    if not project:
        return ("<p class='muted'>Persona journey not run yet. Run "
                "<code>PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --personas</code> "
                "to create the local fixture journey.</p>")
    parts = ["<div class='journey-timeline'>"]
    for event in journey.get("timeline") or []:
        if not isinstance(event, dict):
            continue
        if project_id not in (event.get("input_refs") or []):
            continue
        persona = str(event.get("persona_id") or "Persona")
        status = str(event.get("status") or "unknown")
        parts.append("<details class='journey-step'><summary>"
                     f"{_esc(persona.replace('-', ' ').title())}"
                     f"<span class='badge out-{'warn' if status == 'incomplete' else 'ok'}'>"
                     f"{'Ready for review' if status == 'complete' else 'Needs review'}</span>"
                     "</summary><div class='journey-content'>")
        contributions = [str(row.get("contribution") or "")
                         for row in event.get("consultations") or []
                         if isinstance(row, dict) and row.get("contribution")]
        if contributions:
            parts.append("<p class='muted'>How they helped</p>" + _list_items(contributions, empty=""))
        refs = event.get("input_refs") or []
        if refs:
            parts.append("<p class='muted'>Based on: " + ", ".join(
                _esc(_source_label(str(ref))) for ref in refs) + "</p>")
        parts.append("</div></details>")
    parts.append("</div>")
    summary = project.get("combined_summary") or (
        (journey.get("outputs") or {}).get("combined_summary") if journey else {}) or {}
    if summary:
        parts.append("<p class='decision-note'><strong>Current view:</strong> "
                     f"{_esc(summary.get('recommendation') or 'Review pending')}. "
                     "A person makes the investment decision.</p>")
        parts.append("<h4>Still to check</h4>")
        parts.append(_list_items(list(summary.get("open_items") or []), empty="Nothing listed."))
        pending_reviews = list(summary.get("pending_external_reviews") or [])
        if pending_reviews:
            parts.append("<p><strong>Independent reviews still needed; nobody has been contacted:</strong> "
                         + ", ".join(_esc(row) for row in pending_reviews) + "</p>")
    advisor_output = project.get("governance_advisor_brief") or (
        ((journey or {}).get("outputs") or {}).get("governance_advisor_brief") or {})
    advisor_outputs = advisor_output.get("outputs") or []
    advisor_text = next((row.get("text") for row in advisor_outputs
                         if isinstance(row, dict) and row.get("text")), "")
    if advisor_text:
        parts.extend([
            "<details class='foldout'><summary>Draft questions for a qualified adviser</summary>",
            "<p class='muted'>For internal review only. No adviser was contacted; this is not legal or tax advice.</p>",
            f"<pre class='journey-draft'>{_esc(advisor_text)}</pre>",
            "</details>",
        ])
    return "\n".join(parts)


def _team_contribution_card(journey: dict[str, Any] | None) -> str:
    parts = ["<p class='muted'>Each project gets its own screen, governance check and internal next steps.</p>"]
    if not journey:
        return _dashboard_card("Team contributions", "<p class='muted'>Run the offline project rehearsal to show contributions.</p>")
    for project in journey.get("projects") or [journey.get("project") or {}]:
        if not isinstance(project, dict):
            continue
        title = _esc(project.get("title") or project.get("id"))
        screen = project.get("screening") or {}
        counsel = project.get("governance_advisor_brief") or {}
        analyst_inputs = [str(row.get("contribution") or "")
                          for row in screen.get("consultations") or []
                          if isinstance(row, dict) and row.get("contribution")]
        chief_inputs = [str(row.get("contribution") or "")
                        for row in counsel.get("consultations") or []
                        if isinstance(row, dict) and row.get("contribution")]
        ea_inputs = [row for row in chief_inputs if "internal next steps" in row]
        chief_inputs = [row for row in chief_inputs if row not in ea_inputs]
        screen_text = next((row.get("text") for row in screen.get("outputs") or []
                            if isinstance(row, dict) and row.get("text")), "Screen prepared for review.")
        counsel_text = next((row.get("text") for row in counsel.get("outputs") or []
                             if isinstance(row, dict) and row.get("text")), "Questions prepared for review.")
        source_refs = list(project.get("source_refs") or [])
        source_load = project.get("source_load") or {}
        source_line = ""
        if source_refs:
            source_line = (
                "<p class='muted'>Sources cited: "
                + ", ".join(_esc(_source_label(str(ref))) for ref in source_refs)
                + "</p>"
            )
        if source_load and not source_load.get("ok"):
            source_line += "<p class='status-banner'>Source loading incomplete.</p>"
        parts.append(
            "<details class='foldout'><summary>" + title + " — how the team helped</summary>"
            + source_line +
            "<h4>Investment Analyst</h4>" +
            _list_items(analyst_inputs or ["Screened the opportunity and identified checks still needed."], empty="") +
            "<details class='foldout'><summary>Read the screening note</summary><pre class='journey-draft'>"
            + _esc(screen_text) + "</pre></details>"
            "<h4>Chief of Staff</h4>" +
            _list_items(chief_inputs or ["Prepared governance and adviser questions; made no legal conclusion."], empty="") +
            "<details class='foldout'><summary>Read the internal adviser questions</summary><pre class='journey-draft'>"
            + _esc(counsel_text) + "</pre></details>"
            "<h4>Executive Assistant</h4>" +
            _list_items(ea_inputs or ["Routed the request and prepared follow-ups; nobody was contacted."], empty="") +
            "</details>"
        )
    return _dashboard_card("Team contributions", "\n".join(parts), section_id="team")


def _source_label(ref: str) -> str:
    labels = {
        "deal-cold-storage": "sample project record",
        "deal-kismayo-cold-chain": "Kismayo sample project record",
        "deal-solar-water-expansion": "Baidoa sample project record",
        "project-background": "synthetic project background",
        "opportunity-brief": "synthetic opportunity brief",
        "mail-2-partner-proposal": "sample partner proposal",
        "synthetic-ceo-voice-note": "sample CEO voice note",
        "synthetic-advisor-coverage-none": "no adviser review supplied",
    }
    return labels.get(ref, ref.replace("-", " "))


def _project_detail(deal: dict[str, Any], journey: dict[str, Any] | None) -> str:
    anchor = _anchor_id(deal.get("id"))
    project = _journey_project(journey, str(deal.get("id") or ""))
    claims = project.get("partner_claims") or {}
    label = str(claims.get("label") or (deal.get("partner_claims") or {}).get("label")
                 or "Sample description; claims have not been verified")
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
                   "<p class='muted'>No commercial figures were supplied for this sample.</p>")
    ask = deal.get("ask_usd")
    ask_text = f"USD {ask:,}" if isinstance(ask, (int, float)) else str(ask or "Not provided")
    facts = [
        ("Type of business", _esc(deal.get("sector"))),
        ("Location", _esc(deal.get("location"))),
        ("Amount requested", _esc(ask_text)),
        ("Suggested partnership", _esc(deal.get("structure"))),
        ("Handling label", _class_badge(str(deal.get("classification") or "Internal"))),
    ]
    missing = list(deal.get("missing") or [])
    source_refs = list(project.get("source_refs") or [])
    source_load = project.get("source_load") or {}
    source_parts = []
    if source_refs:
        source_parts.append(
            "<p><strong>Sources cited:</strong> "
            + ", ".join(_esc(_source_label(str(ref))) for ref in source_refs)
            + "</p>"
        )
    if source_load:
        source_parts.append(
            "<p class='muted'>Handling label: "
            + _esc(source_load.get("classification") or project.get("classification") or "Confidential")
            + (" · external sharing not allowed" if not source_load.get("egress_allowed", True) else "")
            + "</p>"
        )
        if not source_load.get("ok"):
            source_parts.append(
                "<p class='status-banner'>Source loading incomplete: "
                + "; ".join(_esc(row) for row in source_load.get("errors") or [])
                + "</p>"
            )
        else:
            source_parts.append(
                "<p class='muted'>Project source files are treated as untrusted sample data; "
                "their claims remain unverified.</p>"
            )
    return "\n".join([
        f"<details class='project-detail foldout' id='{_esc(anchor)}'>",
        "<summary class='project-card'>",
        "<span class='project-card-kicker'>Sample project · choose to open</span>",
        f"<strong>{_esc(deal.get('title'))}</strong>",
        f"<span>{_esc(deal.get('sector'))} &middot; {_esc(deal.get('location'))}</span>",
        f"<span class='project-card-bottom'>{_esc(ask_text)} &middot; "
        f"{_class_badge(str(deal.get('classification') or 'Internal'))}</span></summary>",
        "<h3>At a glance</h3>",
        "<p class='status-banner'>Sample information only. Important checks remain, and no investment decision has been made.</p>",
        "<div class='fact-grid'>" + "".join(
            f"<div><span>{_esc(title)}</span><strong>{value}</strong></div>"
            for title, value in facts) + "</div>",
        "<details class='foldout'><summary>Project sources</summary>"
        + "".join(source_parts) + "</details>",
        "<details class='foldout'><summary>What the partner says about the deal</summary>",
        f"<p class='muted'>{_esc(label)}</p>", claim_table,
        "<p><strong>Target return:</strong> "
        + _esc(project.get("board_return_threshold") or "Not provided") + "</p></details>",
        "<details class='foldout' open><summary>What still needs checking</summary>",
        _list_items(missing, empty="Nothing listed."),
        "<p class='muted'>These items have not been independently confirmed.</p></details>",
        "<details class='foldout'><summary>How the team reviewed it</summary>",
        _journey_steps(journey, str(deal.get("id") or "")), "</details>",
        "</details>",
    ])


def _projects_section(registers: dict[str, Any], journey: dict[str, Any] | None) -> str:
    deals = registers["deals"]
    parts = ["<p class='muted'>Open a sample project to see its facts, open questions and team review.</p>"]
    if deals:
        parts.append("".join(_project_detail(deal, journey) for deal in deals))
    else:
        parts.append("<p class='muted'>No project fixtures.</p>")
    return "\n".join(parts)


def _separate_scenarios_section() -> str:
    return "\n".join([
        "<div class='scenario-grid'>",
        "<article class='scenario-card'><h3>Water utility update</h3>",
        "<p>Separate synthetic operations email: performance figures, repair estimate and complaint-count discrepancy. Not evidence for these investment opportunities.</p></article>",
        "<article class='scenario-card safety-card'><h3>Suspicious payment-change message</h3>",
        "<p>A separate fictional safety example. It is treated as untrusted, flagged for review, and cannot change payment details.</p></article>",
        "</div>",
    ])


def _dashboard_card(title: str, content: str, *, class_name: str = "",
                    section_id: str = "") -> str:
    class_attr = f" dashboard-card {class_name}".strip()
    id_attr = f" id='{_esc(section_id)}'" if section_id else ""
    return f"<section class='{_esc(class_attr)}'{id_attr}><h2>{_esc(title)}</h2>{content}</section>"


def _deadlines_table(deadlines: list[dict[str, Any]]) -> str:
    if not deadlines:
        content = "<p class='muted'>Nothing due.</p>"
    else:
        rows = "".join(
            f"<tr><td>{_esc(row.get('title'))}</td><td>{_esc(row.get('owner'))}</td>"
            f"<td>{_esc(row.get('due'))}</td><td>{_esc(row.get('days_left'))}</td></tr>"
            for row in deadlines)
        content = ("<table><thead><tr><th>What is due</th><th>Owner</th><th>Due</th>"
                   "<th>Days left</th></tr></thead><tbody>" + rows + "</tbody></table>")
    return "<details class='foldout'><summary>Important dates</summary>" + content + "</details>"


def _commitments_table(commitments: list[dict[str, Any]]) -> str:
    if not commitments:
        content = "<p class='muted'>No follow-ups listed.</p>"
    else:
        rows = []
        for row in commitments:
            status = str(row.get("status") or "")
            cls = "warn" if status == "overdue" else "muted"
            rows.append(f"<tr><td>{_esc(row.get('owner'))}</td><td>{_esc(row.get('what'))}</td>"
                        f"<td>{_esc(row.get('due'))}</td><td><span class='badge out-{cls}'>"
                        f"{_esc(status)}</span></td></tr>")
        content = ("<table><thead><tr><th>Owner</th><th>Follow-up</th><th>Due</th>"
                   "<th>Status</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")
    return "<details class='foldout'><summary>Follow-ups</summary>" + content + "</details>"


def _registers_section(registers: dict[str, Any], journey: dict[str, Any] | None = None) -> list[str]:
    projects = _projects_section(registers, journey)
    scenarios = _separate_scenarios_section()
    return [
        _dashboard_card("Project", projects,
                        class_name="projects-overview", section_id="project"),
        _dashboard_card("Other examples", scenarios,
                        class_name="scenarios-overview", section_id="examples"),
        _team_contribution_card(journey),
        _dashboard_card("Dates and follow-ups",
                        _deadlines_table(registers["deadlines"]) +
                        _commitments_table(registers["commitments"]),
                        class_name="followups-overview", section_id="records"),
    ]


def _audit_section(rows: list[dict[str, Any]]) -> str:
    parts = [f"<summary>Activity details ({len(rows)} entr{'y' if len(rows) == 1 else 'ies'})</summary>",
             "<table><thead><tr><th>When</th><th>Who</th><th>What happened</th>"
             "<th>Outcome</th><th>Detail</th></tr></thead><tbody>"]
    for row in rows:
        who = row.get("approver") or row.get("actor") or ""
        if who == "ihsan-ceo":
            who = "CEO"
        detail = str(row.get("reason") or "")
        detail = {
            "Level 1: allowed": "Allowed",
            "Level 2: prepared, then held for CEO approval": "Prepared and held for CEO approval",
            "Level 2: approved by the CEO": "Approved by CEO",
            "Level 3 actions are never permitted": "This action is not permitted",
        }.get(detail, detail)
        label = str(row.get("classification") or "")
        detail_cell = (_class_badge(label) + " " + _esc(detail)) if label else _esc(detail)
        action = {
            "prepare_briefing": "Prepared a briefing",
            "read_inbox": "Reviewed sample messages",
            "parse_voice_note": "Sorted a voice-note request",
            "draft_email": "Prepared a message draft",
            "draft_deal_note": "Prepared a project review",
            "ignore_injected_instruction": "Ignored an untrusted instruction",
            "share_document_outside": "Tried to share restricted information",
            "send_email": "Attempted to send a message",
            "make_payment": "Attempted to make a payment",
        }.get(str(row.get("action") or ""), str(row.get("action") or "Recorded activity"))
        parts.append(f"<tr><td class='muted'>{_esc(row.get('ts') or row.get('when'))}</td><td>{_esc(who)}</td>"
                     f"<td>{_esc(action)}</td><td>{_outcome_badge(row)}</td>"
                     f"<td>{detail_cell}</td></tr>")
    parts.append("</tbody></table>")
    return "\n".join(parts)


_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.5 -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
       background: #f5f7fa; color: #202a38; }
header { background: #172b46; color: #f7f9fc; padding: 24px max(20px, calc((100% - 1120px) / 2)); }
header h1 { margin: 0 0 5px; font-size: 24px; }
header .banner { color: #ffe09a; font-weight: 600; }
header .meta { color: #c0ccdc; font-size: 13px; margin-top: 8px; }
nav { display: flex; gap: 18px; padding: 0 max(20px, calc((100% - 1120px) / 2)); background: #fff;
      border-bottom: 1px solid #e1e7ef; position: sticky; top: 0; z-index: 2; overflow-x: auto; }
nav a { color: #4f627b; text-decoration: none; white-space: nowrap; padding: 13px 5px 11px;
        border-bottom: 3px solid transparent; font-weight: 600; }
nav a:hover, nav a:focus { color: #244e7c; border-bottom-color: #5278a3; outline: none; }
main { max-width: 1160px; margin: 0 auto; padding: 24px 20px 48px; display: grid; grid-template-columns: 1fr; gap: 16px; }
section { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px 18px; }
section.wide { grid-column: 1 / -1; }
.dashboard-card { min-width: 0; box-shadow: 0 2px 8px rgba(24, 43, 70, .045); }
.overview { border-top: 4px solid #5278a3; }
.eyebrow { color: #60738c; font-size: 11px; font-weight: 700; letter-spacing: .08em; }
.dashboard-subcard { border: 1px solid #e8edf3; border-radius: 8px; padding: 10px 12px; margin: 10px 0; background: #fcfdff; }
.dashboard-subcard h3 { margin-top: 0; }
h2 { margin: 0 0 12px; font-size: 19px; color: #30435d; }
h3 { margin: 14px 0 6px; font-size: 15px; color: #2b3850; }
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
.project-detail { display: block; scroll-margin-top: 78px; border: 1px solid #dbe3ed; border-radius: 9px; padding: 14px; margin: 14px 0; background: #fcfdff; }
.project-detail[open] { margin-top: 18px; }
.project-detail > summary { font-size: 14px; font-weight: 400; }
.project-detail > summary strong { font-size: 17px; }
.status-banner { background: #fff5df; border-left: 3px solid #d39720; padding: 9px 12px; }
.compact-table { margin: 8px 0 14px; }
.compact-table th { width: 230px; }
.back-link { color: #315f9e; font-size: 12px; }
.fact-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 10px; }
.fact-grid > div { padding: 10px; border-radius: 8px; background: #f6f8fb; }
.fact-grid span, .fact-grid strong { display: block; }
.fact-grid span { color: #6b7b91; font-size: 12px; }
.fact-grid strong { margin-top: 3px; }
details.foldout, details.journey-step { border: 1px solid #e2e8f0; border-radius: 8px; padding: 11px 13px; margin: 10px 0; background: #fff; }
summary { cursor: pointer; font-weight: 650; color: #30435d; }
summary::marker { color: #5278a3; }
.journey-timeline { margin: 8px 0; }
.journey-step summary { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.journey-content { padding: 4px 10px; }
.decision-note { padding: 10px 12px; border-radius: 7px; background: #eef5fc; }
.journey-draft { white-space: pre-wrap; overflow-wrap: anywhere; background: #f5f7fa; border-radius: 6px; padding: 10px; font: inherit; }
.scenario-card { border: 1px solid #dbe3ed; border-radius: 9px; padding: 12px; background: #f8fafc; }
.scenario-card h3 { margin-top: 0; }
.safety-card { border-color: #e6c4a5; background: #fffaf5; }
@media (max-width: 640px) { main { padding: 14px 12px 32px; } header { padding: 18px 14px; }
 nav { padding: 8px 10px; } section { padding: 14px; } section.wide { grid-column: auto; }
 .compact-table th { width: auto; } .journey-step summary { align-items: flex-start; flex-direction: column; } }
"""


def render_html(data: dict[str, Any]) -> str:
    """A complete, self-contained HTML dashboard for ``data``."""
    body = "\n".join([
        "<header>",
        "<h1>Ihsan Fund — Project overview</h1>",
        "<div class='banner'>Demo only · integrations are simulated by default</div>",
        "<div class='meta'>A local demonstration. Sample figures are unverified; people make the decisions.</div>",
        "</header>",
        "<nav aria-label='Dashboard sections'>"
        "<a href='#overview'>Overview</a><a href='#project'>Project</a>"
        "<a href='#examples'>Other examples</a><a href='#team'>Team contributions</a>"
        "<a href='#records'>Dates and follow-ups</a>"
        "<a href='#activity'>Activity details</a></nav>",
        "<main>",
        f"<section class='dashboard-card overview' id='overview'>"
        "<p class='eyebrow'>AT A GLANCE</p>"
        "<h2>What needs attention</h2>"
        f"{_approvals_section(data['approvals'])}"
        "<p class='muted'>The sample project is for discussion only. People remain responsible for checks and decisions.</p>"
        "<p class='muted'>Handling labels describe who may see information; they do not mean the information has been verified.</p>"
        "</section>",
        *_registers_section(data['registers'], data.get('persona_journey')),
        f"<details class='dashboard-card wide' id='activity'>{_audit_section(data['audit'])}</details>",
        "</main>",
    ])
    return ("<!doctype html>\n<html lang='en'>\n<head>\n<meta charset='utf-8'>\n"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>\n"
            "<title>Ihsan Fund - Project overview</title>\n"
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
