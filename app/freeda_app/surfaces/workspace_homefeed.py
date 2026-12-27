"""The workspace home feed: inbox, calendar, tasks, brief and career HTML.

Extracted from ``workspace`` — the pure rendering families. Constants and
state stay in the facade; access goes through ``_facade()``."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _relative_age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _notif_row_html(item: dict[str, Any], now: float, prefix: str) -> str:
    """One notification row; ``prefix`` namespaces the classes for each list.

    The Home notifications widget uses the ``notif`` prefix; the header bell's
    panel uses ``notif-bell`` so the two lists act independently.
    """
    import html as _html

    level = str(item.get("level") or "info")
    dot, tag_cls = _facade()._LEVEL_STYLE.get(level, _facade()._LEVEL_STYLE["info"])
    read = not bool(item.get("unread"))
    title = _html.escape(str(item.get("title") or ""))
    body = _html.escape(str(item.get("body") or ""))
    source = _html.escape(str(item.get("source") or "")) or level.capitalize()
    when = _html.escape(_relative_age(now - float(item.get("created") or now)))
    nid = _html.escape(str(item.get("id") or ""))
    target = item.get("target") if isinstance(item.get("target"), dict) else {}
    twidget = _html.escape(str(target.get("widget") or ""))
    tmail = _html.escape(str(target.get("mail_id") or ""))
    return (
        '<div data-notif-id="' + nid + '"'
        ' data-notif-target-widget="' + twidget + '"'
        ' data-notif-target-mail="' + tmail + '"'
        ' data-notif-unread="'
        + ("false" if read else "true") + '" '
        'class="' + prefix + '-row py-3 flex items-start justify-between gap-3'
        + (" opacity-75" if read else "") + '">'
        '<div class="flex items-start gap-3 min-w-0">'
        '<span class="' + prefix + '-dot w-2 h-2 rounded-full ' + dot + ' mt-1.5 shrink-0"></span>'
        '<div class="min-w-0"><div class="flex flex-wrap items-center gap-2">'
        '<span class="text-[13.5px] font-medium text-[#f8fafc]">' + title + '</span>'
        '<span class="px-1.5 py-0.5 rounded ' + tag_cls + ' text-[10px] font-mono">' + source + '</span>'
        '</div>'
        '<p class="mt-0.5 text-xs text-[#94a3b8] leading-relaxed">' + body + '</p>'
        '</div></div>'
        '<div class="flex items-center gap-2.5 shrink-0">'
        '<span class="text-[11px] font-mono text-[#64748b]">' + when + '</span>'
        '<button type="button" class="' + prefix + '-dismiss-btn text-[11px] text-[#7f8ca8] '
        'hover:text-white cursor-pointer" title="Dismiss notification">&times;</button>'
        '</div></div>'
    )


def _notifications_bell_html() -> tuple[str, int]:
    """The header bell panel's rows and unread count.

    The owner's notifications rendered with a ``notif-bell-`` class namespace
    so the panel's controls never collide with anything else. Empty when there
    is nothing to show, so the panel's own empty state shows instead.
    """
    import time

    try:
        from freeda_core import notifications as store

        rows = store.items()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return "", 0
    if not rows:
        return "", 0
    now = time.time()
    unread = sum(1 for item in rows if item.get("unread"))
    return "\n".join(_notif_row_html(item, now, "notif-bell") for item in rows), unread


def _inbox_note_html(text: str) -> str:
    import html as _html

    return ('<p class="py-3 text-xs text-[#7f8ca8] leading-relaxed">'
            + _html.escape(text) + "</p>")


def _inbox_rows_html(rows: list[dict[str, Any]], now: float) -> str:
    """The newest threads as rows: subject, sender + snippet, and relative age.

    Gmail rows link to Gmail with a sky dot and a sky "Gmail" chip; Outlook rows
    (``source == "outlook"``) link to Outlook with a violet dot and chip. Read rows
    are dimmed with a grey dot. Rows past ``_INBOX_PREVIEW`` carry ``inbox-extra
    hidden`` so "Show more" reveals them.
    """
    import html as _html

    parts = []
    for i, item in enumerate(rows):
        mid = _html.escape(str(item.get("id") or ""))
        sender = _html.escape(str(item.get("sender") or "")) or "(unknown sender)"
        subject = _html.escape(str(item.get("subject") or "")) or "(no subject)"
        snippet = _html.escape(str(item.get("snippet") or ""))
        ts = float(item.get("ts") or 0.0)
        when = _html.escape(_relative_age(now - ts)) if ts else ""
        detail = sender + ((" &middot; " + snippet) if snippet else "")
        is_read = bool(item.get("read"))
        if str(item.get("source") or "") == "outlook":
            href = str(item.get("url") or "") or "https://outlook.office.com/mail/"
            dot = "bg-violet-400"
            tag = ('<span class="ml-2 px-1.5 py-0.5 rounded bg-violet-500/15 '
                   'border border-violet-400/30 text-[10px] font-mono text-violet-300 '
                   'align-middle">Outlook</span>')
        else:
            href = "https://mail.google.com/mail/u/0/#inbox/" + mid
            dot = "bg-[#38bdf8]"
            tag = ('<span class="ml-2 px-1.5 py-0.5 rounded bg-sky-500/15 '
                   'border border-sky-400/30 text-[10px] font-mono text-sky-300 '
                   'align-middle">Gmail</span>')
        if is_read:
            dot = "bg-[#3b4a63]"
        row_class = ("inbox-mail-row py-3 flex items-start justify-between gap-3 "
                     "hover:bg-[#0d2650]/40 rounded transition-colors"
                     + (" inbox-extra hidden" if i >= _facade()._INBOX_PREVIEW else "")
                     + (" opacity-70" if is_read else ""))
        parts.append(
            '<a href="' + _html.escape(href) + '" target="_blank" '
            'rel="noopener" class="' + row_class + '">'
            '<div class="flex items-start gap-3 min-w-0">'
            '<span class="w-2 h-2 rounded-full ' + dot + ' mt-1.5 shrink-0"></span>'
            '<div class="min-w-0">'
            '<div class="text-[13px] font-medium text-[#f8fafc] truncate">' + subject + tag + '</div>'
            '<div class="text-xs text-[#7f8ca8] truncate">' + detail + '</div>'
            '</div></div>'
            '<span class="text-[11px] font-mono text-[#64748b] shrink-0">' + when + '</span>'
            '</a>'
        )
    return "\n".join(parts)


def _inbox_more_html() -> str:
    """The "Show more" button the page toggles (only when rows exceed the preview)."""
    return ('<button type="button" id="inboxMoreBtn" aria-expanded="false" '
            'class="inbox-more w-full mt-2 py-1.5 rounded-full border border-[#194b8c] '
            'text-[11px] font-medium text-[#38bdf8] hover:text-white hover:border-[#2d88ff] '
            'transition-colors cursor-pointer">Show more</button>')


def _inbox_source_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One inbox's rows, unread first then newest first within each group."""
    unread = sorted((r for r in rows if not r.get("read")),
                    key=lambda r: float(r.get("ts") or 0.0), reverse=True)
    read = sorted((r for r in rows if r.get("read")),
                  key=lambda r: float(r.get("ts") or 0.0), reverse=True)
    return unread + read


def _merge_inbox_sources(buckets: list[list[dict[str, Any]]], cap: int) -> list[dict[str, Any]]:
    """Interleave the inboxes so no single source crowds the others off the card.

    Each bucket is one source's rows; it is ordered unread-first, newest-first by
    :func:`_inbox_source_order`. We take one row per source in turn until ``cap`` is
    reached, so a chatty inbox (many newer messages) cannot hide another inbox's
    newest mail. A single non-empty source keeps its own order.
    """
    orders = [_inbox_source_order(b) for b in buckets if b]
    merged: list[dict[str, Any]] = []
    i = 0
    while len(merged) < cap and any(i < len(order) for order in orders):
        for order in orders:
            if i < len(order):
                merged.append(order[i])
                if len(merged) >= cap:
                    break
        i += 1
    return merged


def _gmail_inbox_html() -> dict[str, str]:
    """The Home inbox card's live state, or the demo mode when the flag is off.

    Never touches the network. Merges the owner's Gmail and (when
    ``FREEDA_OFFICE_365`` is on) Outlook, newest first. The mini card shows the
    first ``_INBOX_PREVIEW``; a "Show more" button (``more``) reveals the rest up
    to ``_INBOX_EXPANDED``. Unread rows come before recently-read ones. A cold or
    stale cache shows the last rows (or a short loading note) and asks the page to
    refresh through the bridge.
    """
    if not _facade().gmail_inbox.enabled():
        return {"mode": "demo", "badge": "3 Unread", "rows": "", "refresh": "0", "more": ""}

    now = time.time()
    use_outlook = _facade().outlook_inbox.enabled()
    gmail_ready = _facade().gmail_inbox.available()
    outlook_ready = use_outlook and _facade().outlook_inbox.available()
    if not gmail_ready and not outlook_ready:
        hint = _facade().gmail_inbox.setup_hint() or "Gmail is not connected."
        return {"mode": "live", "badge": "Not set up",
                "rows": _inbox_note_html(hint), "refresh": "0", "more": ""}

    gmail_rows: list[dict[str, Any]] = []
    outlook_rows: list[dict[str, Any]] = []
    notes: list[str] = []
    stale = False
    cold = False

    if gmail_ready:
        with _facade()._INBOX_LOCK:
            snap = dict(_facade()._INBOX_CACHE)
        grown = list(snap.get("rows") or [])
        gerr = str(snap.get("error") or "")
        gmail_rows = grown
        gcold = snap.get("status") != "ready"
        cold = cold or gcold
        stale = stale or gcold or (now - float(snap.get("at") or 0.0)) >= _facade()._INBOX_TTL
        if gerr and grown:
            notes.append("Gmail refresh failed: " + gerr)
        elif gerr:
            notes.append(_facade().gmail_inbox.error_note(gerr))
    else:
        notes.append(_facade().gmail_inbox.setup_hint() or "Gmail is not connected.")

    if outlook_ready:
        with _facade()._OUTLOOK_INBOX_LOCK:
            osnap = dict(_facade()._OUTLOOK_INBOX_CACHE)
        orows = list(osnap.get("rows") or [])
        oerr = str(osnap.get("error") or "")
        outlook_rows = orows
        ocold = osnap.get("status") != "ready"
        cold = cold or ocold
        stale = stale or ocold or (now - float(osnap.get("at") or 0.0)) >= _facade()._OUTLOOK_INBOX_TTL
        if oerr and orows:
            notes.append("Outlook refresh failed: " + oerr)
        elif oerr:
            notes.append("Could not read Outlook: " + oerr)
    elif use_outlook:
        notes.append(_facade().outlook_inbox.setup_hint() or "Outlook is not connected.")

    rows = _merge_inbox_sources([gmail_rows, outlook_rows], _facade()._INBOX_EXPANDED)
    unread_shown = sum(1 for r in rows if not r.get("read"))
    refresh = "1" if (stale or cold) else "0"

    if rows:
        body = _inbox_rows_html(rows, now) + "".join(_inbox_note_html(n) for n in notes)
        badge = f"{unread_shown} unread" if unread_shown else "Recent"
        more = _inbox_more_html() if len(rows) > _facade()._INBOX_PREVIEW else ""
        return {"mode": "live", "badge": badge, "rows": body, "refresh": refresh,
                "more": more}
    if notes:
        return {"mode": "live", "badge": "Inbox",
                "rows": "".join(_inbox_note_html(n) for n in notes),
                "refresh": refresh, "more": ""}
    if cold:
        return {"mode": "live", "badge": "\u2026",
                "rows": _inbox_note_html("Loading your inbox\u2026"), "refresh": "1", "more": ""}
    return {"mode": "live", "badge": "All caught up",
            "rows": _inbox_note_html("You're all caught up."), "refresh": refresh, "more": ""}


def _inbox_cache_fetch() -> dict[str, Any]:
    """Read Gmail into the cache and return the new snapshot (bridge thread only).

    A failed read keeps the last good rows and just records the reason, so a
    transient failure (an SSL "record layer failure" on a reused connection) never
    blanks the card; the next successful read replaces them.
    """
    try:
        rows, error = _facade().gmail_inbox.fetch(limit=_facade()._INBOX_FETCH, query=_facade()._INBOX_QUERY)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _facade()._INBOX_LOCK:
        previous = list(_facade()._INBOX_CACHE.get("rows") or [])
        keep = bool(error) and not rows and bool(previous)
        _facade()._INBOX_CACHE.update({"at": time.time(), "rows": previous if keep else rows,
                             "error": error, "status": "ready"})
        return dict(_facade()._INBOX_CACHE)


def _outlook_inbox_fetch() -> dict[str, Any]:
    """Read the Outlook inbox into its cache (bridge thread only)."""
    try:
        rows, error = _facade().outlook_inbox.fetch(limit=_facade()._INBOX_FETCH)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _facade()._OUTLOOK_INBOX_LOCK:
        _facade()._OUTLOOK_INBOX_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                     "status": "ready"})
        return dict(_facade()._OUTLOOK_INBOX_CACHE)
























def _career_score_style(score: int) -> str:
    if score >= 85:
        return "bg-emerald-500/15 border border-emerald-400/30 text-emerald-300"
    if score >= 70:
        return "bg-sky-500/15 border border-sky-400/30 text-sky-300"
    return "bg-amber-500/15 border border-amber-400/30 text-amber-300"


def _career_html() -> dict[str, str]:
    """The Home career widgets' fragments from the owner's briefing and job store.

    Gated by ``FREEDA_CAREER``: when it is off, both widgets show an "off" state
    and no career file or database is touched, so the flag-off path is unchanged.
    """
    import html as _html

    def esc(value: Any) -> str:
        return _html.escape(str(value or ""))

    off = {
        "status_span": ('<span id="careerStatusText" class="text-xs font-medium '
                        'text-[#7f8ca8]">Career agent off</span>'),
        "score": "—",
        "arc": "0 220",
        "count": "Enable FREEDA_CAREER to see your briefing.",
        "role": "No briefing yet",
        "subtext": "Set your CV and preferences to start.",
        "drawer": "",
        "badge": "0 shortlisted",
        "rows": '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "cards": '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "active_badge": "0 shortlisted",
    }
    try:
        from freeda_core import career
        from freeda_core.career import briefing as brief, store
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return off
    if not career.enabled():
        return off
    try:
        jobs = store.list_jobs(limit=6)
        shortlisted = (store.count(state="shortlisted") + store.count(state="tailored")
                       + store.count(state="applied"))
        data = brief.read("today") or {}
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return off

    counts = data.get("counts") or {}
    top = jobs[0] if jobs else None
    score_int = 0
    if top and top.get("score") is not None:
        try:
            score_int = max(0, min(100, int(round(float(top["score"])))))
        except (TypeError, ValueError):
            score_int = 0
    new = int(counts.get("new") or 0)
    if not data:
        new = sum(1 for job in jobs if str(job.get("state") or "") in ("new", "briefed"))

    # One briefing-style card per shortlisted (or progressed) role. A role appears
    # here the moment it is shortlisted and keeps its place through tailored/applied.
    active_states = ("shortlisted", "tailored", "applied")
    try:
        active = [job for job in store.list_jobs(limit=100)
                  if str(job.get("state") or "") in active_states]
    except Exception:  # noqa: BLE001 - the widget must render even if the store fails
        active = []

    def _score_of(job: dict[str, Any]) -> float:
        try:
            return float(job.get("score") or 0)
        except (TypeError, ValueError):
            return 0.0

    active.sort(key=_score_of, reverse=True)
    state_text = {"shortlisted": "CV-aligned role",
                  "tailored": "Tailored draft ready",
                  "applied": "Application submitted"}
    cards = []
    for job in active:
        state = str(job.get("state") or "shortlisted")
        chip_cls, _ = _facade()._CAREER_STATE_STYLE.get(state, _facade()._CAREER_STATE_STYLE["new"])
        card_score = max(0, min(100, int(round(_score_of(job)))))
        arc = f"{round(220 * card_score / 100)} 220"
        where = " · ".join(part for part in
                           (esc(job.get("company")), esc(job.get("location"))) if part)
        cards.append(
            '<div class="rounded-lg border border-[#1e294f] bg-[#091128]/60 p-4">'
            '<div class="flex items-center justify-between gap-2">'
            '<div class="flex items-center gap-2.5 text-xs tracking-wider uppercase min-w-0">'
            '<span class="font-mono text-[#7f8ca8] shrink-0">SHORTLISTED</span>'
            f'<span class="font-medium text-[#7f8ca8] truncate">{where}</span></div>'
            f'<span class="px-2 py-0.5 rounded {chip_cls} text-[10px] font-mono shrink-0">'
            f'{esc(state)}</span></div>'
            '<div class="mt-3 flex items-center gap-4">'
            '<div class="relative w-[68px] h-[68px] shrink-0 flex items-center justify-center">'
            '<svg class="w-full h-full -rotate-90" viewBox="0 0 84 84" aria-hidden="true">'
            '<circle cx="42" cy="42" r="35" fill="none" stroke="#18274d" stroke-width="4.5" '
            'stroke-dasharray="220" stroke-linecap="round" />'
            f'<circle cx="42" cy="42" r="35" fill="none" stroke="#1d8cf8" stroke-width="4.5" '
            f'stroke-dasharray="{arc}" stroke-dashoffset="0" stroke-linecap="round" /></svg>'
            '<div class="absolute inset-0 flex flex-col items-center justify-center text-center leading-none">'
            f'<span class="text-[17px] font-semibold text-[#f8fafc] tracking-tight">{card_score}</span>'
            '<span class="mt-1 text-[10px] font-normal text-[#7f8ca8]">match</span></div></div>'
            '<div class="min-w-0">'
            f'<h4 class="text-[15px] font-semibold text-[#f8fafc] leading-snug truncate">'
            f'{esc(job.get("title") or "(no title)")}</h4>'
            f'<p class="mt-1 text-xs text-[#7f8ca8] leading-relaxed">{state_text.get(state, "CV-aligned role")}</p>'
            '</div></div>'
            f'<button type="button" class="career-about-btn mt-3 pt-3 border-t border-[#1e294f] w-full '
            f'text-left cursor-pointer text-xs font-medium text-[#38bdf8] hover:text-sky-300" '
            f'data-career-role="{esc(job.get("id"))}">+ About This Role</button></div>')

    if top:
        role = esc(top.get("title") or "(no title)")
        company = esc(top.get("company") or "")
        role = f"{role} &middot; {company}" if company else role
        state = str(top.get("state") or "")
        subtext = {"tailored": "Tailored draft ready",
                   "applied": "Application submitted"}.get(state, "CV-aligned role")
    else:
        role = "No roles yet"
        subtext = "The next daily run will search your preferences."

    drawer = "".join(
        '<div class="flex items-center justify-between gap-2 text-[#cbd5e1]">'
        f'<span class="min-w-0 truncate">{esc(reason)}</span>'
        '<span class="font-mono text-emerald-300 shrink-0">+</span></div>'
        for reason in ((top or {}).get("reasons") or [])[:3]
    )

    rows = []
    for job in jobs:
        jid = esc(job.get("id"))
        title = esc(job.get("title") or "(no title)")
        company = esc(job.get("company") or "")
        state = str(job.get("state") or "new")
        chip_cls, state_txt = _facade()._CAREER_STATE_STYLE.get(state, _facade()._CAREER_STATE_STYLE["new"])
        try:
            job_score = int(round(float(job.get("score"))))
        except (TypeError, ValueError):
            job_score = 0
        score_cls = _career_score_style(job_score)
        if state in ("new", "briefed"):
            action, label = "shortlist", "Shortlist"
        elif state == "shortlisted":
            action, label = "dismiss", "Dismiss"
        else:
            action, label = "", ""
        button = ""
        if action:
            button = (f'<button type="button" class="career-action-btn px-2.5 py-1 rounded '
                      f'btn-secondary text-[11px] font-medium cursor-pointer" '
                      f'data-career-action="{action}" data-career-id="{jid}">{label}</button>')
        company_chip = (f'<span class="px-1.5 py-0.5 rounded bg-[#131c3d] border border-[#2b3867] '
                        f'text-[10px] font-mono text-[#94a3b8]">{company}</span>' if company else "")
        rows.append(
            '<div class="career-row py-3 flex items-start justify-between gap-3">'
            '<div class="min-w-0"><div class="flex flex-wrap items-center gap-2">'
            f'<span class="text-[13.5px] font-medium text-[#f8fafc]">{title}</span>{company_chip}'
            f'</div><p class="mt-0.5 text-xs text-[#94a3b8]">{state_txt}</p></div>'
            '<div class="flex items-center gap-2 shrink-0">'
            f'<span class="px-2 py-0.5 rounded {score_cls} text-[10px] font-mono">{job_score}</span>'
            f'<span class="px-2 py-0.5 rounded {chip_cls} text-[10px] font-mono">{state_txt}</span>'
            f'{button}</div></div>'
        )

    if data.get("setup"):
        status_text, status_cls = "Set up your CV", "text-[#7f8ca8]"
    elif not jobs:
        status_text, status_cls = "No matches yet", "text-[#7f8ca8]"
    else:
        status_text, status_cls = "Ready for review", "text-emerald-400"

    return {
        "status_span": (f'<span id="careerStatusText" class="text-xs font-medium '
                        f'{status_cls}">{status_text}</span>'),
        "score": str(score_int),
        "arc": f"{round(220 * score_int / 100)} 220",
        "count": (f"{new} new match{'es' if new != 1 else ''} &middot; "
                  f"{shortlisted} shortlisted"),
        "role": role,
        "subtext": subtext,
        "drawer": drawer,
        "badge": f"{shortlisted} shortlisted",
        "rows": "\n".join(rows) if rows
        else '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "cards": "\n".join(cards) if cards
        else '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "active_badge": f"{len(active)} shortlisted",
    }


# Re-exported lazily (PEP 562): leaf modules reach constants and state back
# here — top-level imports would circularly break a direct leaf import.
_LEAF_NAMES = {'_brief_card_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_calendar_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_google_calendar_fetch': 'freeda_app.surfaces.workspace_homefeed_cal', '_google_calendar_row': 'freeda_app.surfaces.workspace_homefeed_cal', '_google_calendar_state': 'freeda_app.surfaces.workspace_homefeed_cal', '_human_due': 'freeda_app.surfaces.workspace_homefeed_cal', '_outlook_calendar_fetch': 'freeda_app.surfaces.workspace_homefeed_cal', '_outlook_calendar_row': 'freeda_app.surfaces.workspace_homefeed_cal', '_outlook_calendar_state': 'freeda_app.surfaces.workspace_homefeed_cal', '_reminders_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_tasks_html': 'freeda_app.surfaces.workspace_homefeed_cal'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
