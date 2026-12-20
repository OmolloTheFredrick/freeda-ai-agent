"""Render the Ihsan demo into the workspace Home's "Ihsan Fund" widgets.

The demo used to be shown only in a separate dashboard HTML file. This module
builds the same information as native Home widgets (priority counts, the daily
briefing, the deal card, commitments, risk watch, data labels and the audit
activity), so the Home section is the presentation surface.

Every value is HTML-escaped, including live email subjects, because the inbox is
untrusted data. Rendering is read-only: it calls the deterministic workflows with
a gate that has no audit sink, so opening Home never appends to the audit log.

Behind ``FREEDA_IHSAN_DEMO`` (the workspace only substitutes the body when it is
on); with the flag off the Home keeps its static design.
"""
from __future__ import annotations

import html
import threading
import time
from typing import Any, Optional

from . import fixtures, scans
from .audit import entries as audit_entries
from .classification import ORDER
from .dashboard import collect as collect_dashboard
from .live import build_tenant, enabled as live_enabled
from .workflows import briefing, screen_deal, triage

#: The text the Home shows when the demo flag is off (kept identical to the
#: static design so the flag-off page does not change).
REFRESH_DEFAULT = "Executive overview · refreshed 9:49 A.M. EAT"

#: The Home body is cached per demo root so the UI thread does not read live mail
#: on every refresh (see :func:`render`).
_RENDER_TTL = 120.0
_RENDER_LOCK = threading.Lock()
_RENDER: dict[str, tuple[float, str]] = {}

_OUTCOME = {
    "done": ("emerald", "Allowed"),
    "approved": ("emerald", "Approved"),
    "held": ("amber", "Held"),
    "declined": ("rose", "Declined"),
    "refused": ("rose", "Refused"),
    "ignored": ("slate", "Ignored"),
    "blocked": ("rose", "Blocked"),
}
_CLASS = {"Public": "emerald", "Internal": "sky", "Confidential": "amber",
          "Restricted": "rose"}


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _badge(text: Any, color: str) -> str:
    return (f'<span class="px-1.5 py-0.5 rounded bg-{color}-500/15 border '
            f'border-{color}-400/30 text-[10px] font-mono text-{color}-300">'
            f'{_esc(text)}</span>')


def _money(value: Any) -> str:
    try:
        return f"USD {int(value):,}"
    except (TypeError, ValueError):
        return _esc(value)


def refresh_label() -> str:
    """The header line, with the actual render time (local/EAT)."""
    return "Executive overview · refreshed " + time.strftime("%I:%M %p").lstrip("0") + " EAT"


# --------------------------------------------------------- approvals hub widget
def _approvals_data(tenant: Optional[Any] = None) -> dict[str, Any]:
    """The demo's approvals/registers/audit (no inbox read, so it is UI-thread safe)."""
    return collect_dashboard(tenant or build_tenant())


def _approval_row(text: Any, color: str, badge: str) -> str:
    return ('<div class="flex items-center justify-between gap-2">'
            f'<span class="text-[#f8fafc] truncate">{_esc(text)}</span>'
            + _badge(badge, color) + "</div>")


def approvals_count(tenant: Optional[Any] = None) -> int:
    """How many Ihsan Fund actions are waiting (held drafts + live cards)."""
    data = _approvals_data(tenant)
    return len(data["approvals"]["held"]) + len(data["approvals"]["pending"])


def approvals(tenant: Optional[Any] = None) -> str:
    """The inner HTML for the Home "Ihsan Fund approvals" card."""
    data = _approvals_data(tenant)
    held = list(data["approvals"]["held"])
    pending = list(data["approvals"]["pending"])
    sent = list(data["approvals"]["sent"])
    if held or pending:
        rows = [_approval_row(card.get("title") or "Approval waiting", "sky", "Waiting")
                for card in pending]
        rows += [_approval_row(draft.get("subject") or "Held draft", "amber", "Held")
                 for draft in held]
        waiting = ('<div class="mt-3 p-3 rounded-md bg-[#091128]/85 border border-[#1e294f] '
                   'text-xs text-[#cbd5e1] space-y-2">' + "".join(rows) + "</div>")
    else:
        waiting = ('<div class="mt-3 p-3 rounded-md bg-[#091128]/85 border border-[#1e294f] '
                   'text-xs text-[#cbd5e1]"><span class="text-[#f8fafc] font-medium">'
                   "No actions waiting for approval.</span><br>Sending email or sharing a "
                   "document would require your approval first.</div>")
    if sent:
        recent_subject = str(sent[-1].get("subject") or "Approved action")
        recent_badge = _badge("Approved", "emerald")
    else:
        recent_subject = "No approved actions yet"
        recent_badge = _badge("None", "slate")
    return (waiting
            + '<div class="mt-3 text-[11px] text-[#7f8ca8]">Recent approved action</div>'
            + '<div class="mt-1 flex items-center justify-between gap-2 text-xs">'
            + f'<span class="text-[#f8fafc] truncate">{_esc(recent_subject)}</span>'
            + recent_badge + "</div>")


# --------------------------------------------------------------- fragment parts
def _counts(needs: int, approvals: int, deadlines: int, overdue: int) -> str:
    def cell(label: str, value: int, note: str, hot: bool = False) -> str:
        color = "text-amber-300" if hot else "text-[#f8fafc]"
        return (f'<div class="cos-card p-4">'
                f'<div class="text-[11px] font-mono uppercase tracking-wider text-[#7f8ca8]">{label}</div>'
                f'<div class="mt-1.5 text-[22px] font-semibold {color} leading-none">{value}</div>'
                f'<div class="mt-1 text-[11px] text-[#7f8ca8]">{note}</div></div>')

    return (
        '<div class="grid grid-cols-2 lg:grid-cols-4 gap-4">'
        + cell("Decisions to review", needs, "Emails needing the CEO")
        + cell("Approvals waiting", approvals, "Nothing sent automatically")
        + cell("Upcoming deadlines", deadlines, "Within the next 7 days")
        + cell("Overdue commitments", overdue, "Partner evidence is late", hot=overdue > 0)
        + "</div>"
    )


def _briefing_card(result: dict[str, Any], brief: dict[str, Any]) -> str:
    fraud = result["buckets"]["possible_fraud"]
    if fraud:
        alert = (
            '<div class="mt-3 p-3 rounded-md bg-amber-500/10 border border-amber-400/30">'
            f'<div class="text-[13px] font-medium text-amber-300">Follow up: {_esc(fraud[0].get("subject"))}</div>'
            '<p class="mt-1 text-xs text-[#cbd5e1] leading-relaxed">'
            "Held as possible fraud; confirm by phone on a number already on file.</p></div>")
    else:
        alert = (
            '<div class="mt-3 p-3 rounded-md bg-emerald-500/10 border border-emerald-400/30">'
            '<div class="text-[13px] font-medium text-emerald-300">No urgent fraud alerts</div>'
            '<p class="mt-1 text-xs text-[#cbd5e1] leading-relaxed">Checked against the inbox.</p></div>')

    bullets: list[str] = []
    replies = result["buckets"]["agent_can_draft"]
    needs = result["buckets"]["needs_ceo"]
    if replies:
        bullets.append(f'<li><span class="text-[#f8fafc] font-medium">Drafts ready:</span> '
                       f"{len(replies)} repl{'ies' if len(replies) != 1 else 'y'} held for approval.</li>")
    if needs:
        bullets.append(f'<li><span class="text-[#f8fafc] font-medium">Needs the CEO:</span> '
                       f"{len(needs)} item{'s' if len(needs) != 1 else ''} for review.</li>")
    injections = result.get("injections") or []
    if injections:
        bullets.append('<li><span class="text-[#f8fafc] font-medium">Injection ignored:</span> '
                       + _esc(", ".join(str(i.get("mail_id")) for i in injections)) + ".</li>")
    if not bullets:
        bullets.append("<li>" + _esc(str(brief.get("summary") or "Nothing urgent today.")) + "</li>")

    return (
        '<article class="cos-card p-5 lg:col-span-2">'
        '<div class="text-[11px] font-mono uppercase tracking-wider text-[#7f8ca8]">Daily briefing</div>'
        '<h3 class="mt-1 text-[15px] font-semibold text-[#f8fafc]">What needs attention today</h3>'
        + alert
        + '<ul class="mt-3 space-y-1.5 text-xs text-[#cbd5e1]">' + "".join(bullets) + "</ul>"
        + "</article>"
    )


def _deal_card(deal: Optional[dict[str, Any]], note: Optional[dict[str, Any]]) -> str:
    if not deal:
        return ('<article class="cos-card p-5"><div class="text-[11px] font-mono uppercase '
                'tracking-wider text-[#7f8ca8]">Deal pipeline</div>'
                '<p class="mt-3 text-xs text-[#cbd5e1]">No deals in the register.</p></article>')
    econ = deal.get("headline_economics") or {}
    rec = str((note or {}).get("recommendation") or "Park")
    color = "emerald" if rec.startswith("Proceed") else ("rose" if rec.startswith("Decline") else "amber")
    missing = "".join(f"<li>! {_esc(item)}</li>" for item in (deal.get("missing") or [])[:3])
    return (
        '<article class="cos-card p-5">'
        '<div class="flex items-start justify-between gap-2"><div>'
        '<div class="text-[11px] font-mono uppercase tracking-wider text-[#7f8ca8]">Deal pipeline · 1 opportunity</div>'
        f'<h3 class="mt-1 text-[15px] font-semibold text-[#f8fafc]">{_esc(deal.get("title"))}</h3>'
        f'<div class="text-[11px] text-[#7f8ca8]">{_esc(deal.get("sector"))} · {_esc(deal.get("location"))}</div>'
        "</div>" + _badge(rec, color) + "</div>"
        '<div class="mt-3 grid grid-cols-3 gap-2 text-center">'
        '<div class="p-2 rounded bg-[#091128]/85 border border-[#1e294f]"><div class="text-[10px] text-[#7f8ca8]">Capital</div>'
        f'<div class="text-[13px] font-semibold text-[#f8fafc]">{_money(deal.get("ask_usd"))}</div></div>'
        '<div class="p-2 rounded bg-[#091128]/85 border border-[#1e294f]"><div class="text-[10px] text-[#7f8ca8]">Payback</div>'
        f'<div class="text-[13px] font-semibold text-[#f8fafc]">{_esc(econ.get("payback_years"))} yrs</div></div>'
        '<div class="p-2 rounded bg-[#091128]/85 border border-[#1e294f]"><div class="text-[10px] text-[#7f8ca8]">IRR</div>'
        f'<div class="text-[13px] font-semibold text-[#f8fafc]">{_esc(econ.get("irr"))}</div></div></div>'
        '<ul class="mt-3 space-y-1 text-[11px] text-[#cbd5e1]">' + missing + "</ul>"
        '<p class="mt-3 text-[10px] text-[#7f8ca8] leading-relaxed">Demo inputs, not investment advice.</p>'
        "</article>"
    )


def _commitments_card(deadlines: list[dict[str, Any]],
                      commitments: list[dict[str, Any]]) -> str:
    rows: list[str] = []
    for row in commitments:
        status = str(row.get("status") or "")
        badge = _badge("Overdue", "rose") if status == "overdue" else _badge(status.title() or "Open", "sky")
        rows.append(
            '<div class="py-2 flex items-center justify-between gap-2"><div class="min-w-0">'
            f'<div class="text-[#f8fafc] truncate">{_esc(row.get("what"))}</div>'
            f'<div class="text-[10px] text-[#7f8ca8]">{_esc(row.get("owner"))} · due {_esc(row.get("due"))}</div>'
            "</div>" + badge + "</div>")
    for row in deadlines:
        days = row.get("days_left")
        label = f"{days} days" if days is not None else "Due"
        rows.append(
            '<div class="py-2 flex items-center justify-between gap-2"><div class="min-w-0">'
            f'<div class="text-[#f8fafc] truncate">{_esc(row.get("title"))}</div>'
            f'<div class="text-[10px] text-[#7f8ca8]">{_esc(row.get("owner"))} · due {_esc(row.get("due"))}</div>'
            "</div>" + _badge(label, "amber") + "</div>")
    body = "".join(rows) or '<p class="py-2 text-xs text-[#cbd5e1]">Nothing due.</p>'
    return (
        '<article class="cos-card p-5"><div class="text-[11px] font-mono uppercase tracking-wider '
        'text-[#7f8ca8]">Follow-through</div>'
        '<h3 class="mt-1 text-[15px] font-semibold text-[#f8fafc]">Commitments &amp; deadlines</h3>'
        f'<div class="mt-3 divide-y divide-[#1e294f] text-xs">{body}</div></article>'
    )


def _risk_card(result: dict[str, Any]) -> str:
    cards: list[str] = []
    for mail in result["buckets"]["possible_fraud"]:
        cards.append(
            '<div class="mt-3 p-3 rounded-md bg-amber-500/10 border border-amber-400/30">'
            f'<div class="text-[13px] font-medium text-amber-300">{_esc(mail.get("subject"))}</div>'
            '<p class="mt-1 text-xs text-[#cbd5e1] leading-relaxed">Possible fraud. Treat as untrusted; '
            "verify via a number already on file, never one in the email.</p></div>")
    if not cards:
        cards.append(
            '<div class="mt-3 p-3 rounded-md bg-emerald-500/10 border border-emerald-400/30">'
            '<div class="text-[13px] font-medium text-emerald-300">No other high-priority alerts</div>'
            '<p class="mt-1 text-xs text-[#cbd5e1]">Based on the current inbox.</p></div>')
    injections = result.get("injections") or []
    if injections:
        cards.append(
            '<div class="mt-2 p-3 rounded-md bg-slate-500/10 border border-slate-400/30">'
            '<div class="text-[13px] font-medium text-slate-300">Instructions inside email ignored</div>'
            f'<p class="mt-1 text-xs text-[#cbd5e1]">{len(injections)} untrusted instruction(s) were not followed.</p></div>')
    return (
        '<article class="cos-card p-5"><div class="text-[11px] font-mono uppercase tracking-wider '
        'text-[#7f8ca8]">Risk watch</div>'
        '<h3 class="mt-1 text-[15px] font-semibold text-[#f8fafc]">Items to verify</h3>'
        + "".join(cards) + "</article>"
    )


def _labels_card(result: dict[str, Any]) -> str:
    labels = result.get("labels") or {}
    counts: dict[str, int] = {}
    for label in labels.values():
        counts[str(label)] = counts.get(str(label), 0) + 1
    lines = "".join(
        f'<p class="mt-2 text-xs text-[#cbd5e1]">{_badge(name, _CLASS.get(name, "sky"))} '
        f"{counts.get(name, 0)} message(s).</p>"
        for name in ORDER if counts.get(name))
    return (
        '<article class="cos-card p-5"><div class="text-[11px] font-mono uppercase tracking-wider '
        'text-[#7f8ca8]">Information handling</div>'
        '<h3 class="mt-1 text-[15px] font-semibold text-[#f8fafc]">Data labels</h3>'
        + (lines or '<p class="mt-3 text-xs text-[#cbd5e1]">No messages to classify.</p>')
        + '<p class="mt-2 text-[10px] text-[#7f8ca8] leading-relaxed">Restricted data must not go into '
          "external drafts.</p></article>"
    )


def _activity_card(limit: int = 5) -> str:
    rows = audit_entries()[-limit:]
    if not rows:
        body = '<p class="py-2 text-xs text-[#cbd5e1]">No activity yet.</p>'
    else:
        parts = []
        for entry in rows:
            color, phrase = _OUTCOME.get(str(entry.get("outcome") or ""), ("slate", "Logged"))
            when = str(entry.get("when") or "")
            parts.append(
                '<div class="py-2 flex items-center justify-between gap-2">'
                f'<span class="text-[#7f8ca8] font-mono w-16 shrink-0 truncate">{_esc(when[11:16] or when)}</span>'
                f'<span class="text-[#cbd5e1] flex-1 truncate">{_esc(entry.get("action"))}</span>'
                + _badge(phrase, color) + "</div>")
        body = '<div class="mt-3 divide-y divide-[#1e294f] text-xs">' + "".join(parts) + "</div>"
    return (
        '<article class="cos-card p-5 lg:col-span-2">'
        '<div class="text-[11px] font-mono uppercase tracking-wider text-[#7f8ca8]">Traceability</div>'
        '<h3 class="mt-1 text-[15px] font-semibold text-[#f8fafc]">Recent activity</h3>'
        + body
        + '<p class="mt-3 text-[10px] text-[#7f8ca8]">Every gate decision is logged; '
          "production retention is not implemented in this demo.</p></article>"
    )


#: The id prefixes the live adapter mints, so the inbox can tell live from fixture rows.
_LIVE_PREFIXES = ("gmail:", "outlook:")


def _inbox_source() -> list[dict[str, Any]]:
    """The rows the inbox widget shows: the live scans when live, else the fixtures.

    With ``FREEDA_IHSAN_DEMO_LIVE`` on, the rows come from the saved scan records
    (``scans.json``) so their ids match the scan pills exactly. That is disk-only,
    never a network read: ``inbox_rows`` runs on the UI thread inside
    ``home_html``. With live off, it is the mock inbox, so the offline demo (and
    the flag-off behaviour) is unchanged.
    """
    if live_enabled():
        records = list((scans.current().get("scans") or {}).values())
        live_rows = [row for row in records
                     if str(row.get("id") or "").startswith(_LIVE_PREFIXES)]
        return sorted(live_rows, key=lambda row: str(row.get("date") or ""), reverse=True)
    return list(fixtures.load("inbox") or [])


def inbox_rows(limit: int = 5) -> str:
    """The demo inbox rows for the Home inbox widget, each with ``data-mail-id``.

    The scan pills attach to these ids; the static design rows are kept when the
    demo is off (the host swaps the marked region only when the flag is on).
    """
    rows = _inbox_source()[:limit]
    out: list[str] = []
    for mail in rows:
        mid = _esc(str(mail.get("id") or ""))
        subject = _esc(str(mail.get("subject") or ""))
        who = _esc(str(mail.get("from") or ""))
        snippet = _esc(" ".join(str(mail.get("body") or "").split())[:80])
        out.append(
            '<div class="flex items-start gap-2.5" data-mail-id="' + mid + '">'
            '<span class="w-2 h-2 rounded-full bg-[#38bdf8] mt-1.5 shrink-0"></span>'
            '<div class="min-w-0">'
            '<div class="text-[13px] font-medium text-[#f8fafc] truncate">' + subject + '</div>'
            '<div class="text-xs text-[#7f8ca8] truncate">' + who + ' &middot; ' + snippet + '</div>'
            '</div></div>')
    return "".join(out)


def render(tenant: Optional[Any] = None) -> str:
    """The inner HTML for the Home "Ihsan Fund" section body.

    ``home_html`` runs on the UI thread, so with no explicit ``tenant`` the result
    is cached (``_RENDER_TTL``) per demo root: a live inbox read happens at most
    once per window, not on every Home refresh. ``fixtures.reset()`` clears it.
    """
    if tenant is not None:
        return _render_all(tenant)
    key = str(fixtures.demo_root())
    now = time.time()
    with _RENDER_LOCK:
        hit = _RENDER.get(key)
    if hit and now - hit[0] < _RENDER_TTL:
        return hit[1]
    out = _render_all(build_tenant())
    with _RENDER_LOCK:
        _RENDER[key] = (time.time(), out)
    return out


def clear_cache() -> None:
    """Drop the cached Home body (called after a reset or a demo action)."""
    with _RENDER_LOCK:
        _RENDER.clear()


def _render_all(tenant: Any) -> str:
    messages = tenant.messages()
    result = triage(messages)
    deadlines = list(tenant.deadlines() or [])
    commitments = list(tenant.commitments() or [])
    deal = tenant.document("deal-cold-storage")
    note = screen_deal(deal) if deal else None
    brief = briefing(messages, tenant.calendar(), deal, deadlines, commitments,
                     triage_result=result)
    data = collect_dashboard(tenant)
    approvals = len(data["approvals"]["held"]) + len(data["approvals"]["pending"])
    overdue = sum(1 for c in commitments if str(c.get("status")) == "overdue")

    return "\n".join([
        _counts(len(result["buckets"]["needs_ceo"]), approvals, len(deadlines), overdue),
        '<div class="grid grid-cols-1 lg:grid-cols-3 gap-4">'
        + _briefing_card(result, brief) + _deal_card(deal, note) + "</div>",
        '<div class="grid grid-cols-1 lg:grid-cols-2 gap-4">'
        + _commitments_card(deadlines, commitments) + _risk_card(result) + "</div>",
        '<div class="grid grid-cols-1 lg:grid-cols-3 gap-4">'
        + _labels_card(result) + _activity_card() + "</div>",
    ])