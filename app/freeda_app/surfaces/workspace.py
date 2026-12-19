"""Freeda Workspace - a full desktop UI bridging the HTML design to Python.

Run this directly for a standalone window:
    python workspace.py

Integrate with Freeda:
    import workspace

    api = workspace.WorkspaceApi()
    win = webview.create_window("Freeda Workspace", html=workspace.PAGE,
                                js_api=api)
    workspace.attach(win, api)   # shares assistant.TTS + one busy lock
"""
from __future__ import annotations

import base64
import difflib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from freeda_app.paths import repo_root
from freeda_app.integrations import gmail_inbox
from freeda_app.integrations import outlook_inbox
from freeda_app.integrations import m365_calendar
from freeda_app.integrations import m365_session
from freeda_app.integrations import google_calendar
from freeda_app.shared import macos_app
from freeda_app.runtime import inplace_restart
import webview


def load_env(path: Optional[Path] = None) -> None:
    """Load the project ``.env`` into this process, with the file winning.

    A standalone window (``python workspace.py``, including the spawn from
    Freeda's app tool) inherits the environment of whatever launched it, and a
    long-lived parent can hand it a stale environment. Reading ``.env`` here
    keeps workspace config -- such as ``FREEDA_TURN_RECOVERY_UI`` -- in step with
    the file, matching ``mobile_bridge.py``. ``freeda.py`` already loads ``.env``
    before importing this module in-process, so that path is unchanged; tests
    import the module (they never run it as ``__main__``), so they keep their
    isolated environment.
    """
    from dotenv import load_dotenv

    load_dotenv(path or Path(__file__).with_name(".env"), override=True)


if __name__ == "__main__":
    load_env()

# Dock identity (macOS): re-exec into a real "Freeda Workspace.app" so the tile
# is named and iconed instead of showing the generic Python rocket.
IDENTITY = macos_app.Identity(
    name="Freeda Workspace",
    bundle_id="ai.freeda.workspace",
    icons=("workspace-icon.png", "freeda-avatar.png"),
    script=__file__,
)

# ---------------------------------------------------------------------------
# The UI (Your HTML)
# ---------------------------------------------------------------------------
# (This is the exact HTML you provided, just wrapped in a Python string)
PAGE = (repo_root() / "assets" / "workspace.html").read_text(encoding="utf-8")


def _embed_asset(html: str, filename: str, needle: Optional[str] = None,
                 mime: Optional[str] = None, replace: str = "{uri}") -> str:
    """Inline a local image as a data URI in ``html``.

    pywebview renders a raw HTML string without a base URL, so relative asset
    paths never resolve. ``needle`` (default: the bare filename) is what gets
    replaced, so callers can scope the substitution to avoid bloating comments.
    ``replace`` is the template written in its place: ``{uri}`` becomes the data
    URI, letting callers keep surrounding markup (such as ``src="..."``) intact.
    A missing file is left untouched; callers keep a fallback for that case.
    """
    from freeda_app.paths import asset_path

    path = asset_path(filename) or Path(__file__).with_name(filename)
    if not path.is_file():
        return html
    if mime is None:
        mime = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
        }.get(path.suffix.lower(), "application/octet-stream")
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return html
    uri = f"data:{mime};base64,{data}"
    return html.replace(needle or filename, replace.format(uri=uri))


def _embed_face(html: str) -> str:
    """Inline ``freeda-face.png`` so the orb face survives ``html=`` loading."""
    return _embed_asset(html, "freeda-face.png",
                        needle='src="freeda-face.png"', replace='src="{uri}"')


def _embed_avatar(html: str) -> str:
    """Inline ``freeda-avatar.jpg`` so the chat avatar survives ``html=`` loading."""
    return _embed_asset(html, "freeda-avatar.jpg")


_HOME_PAGE: Optional[str] = None


def _home_page() -> str:
    """The static homepage HTML (``assets/workspace_home.html``), read once.

    Shown in the workspace's own Home view (an iframe over the centre column),
    not a separate window.
    """
    global _HOME_PAGE
    if _HOME_PAGE is None:
        try:
            _HOME_PAGE = (repo_root() / "assets" / "workspace_home.html").read_text(
                encoding="utf-8")
        except OSError:
            _HOME_PAGE = (
                "<!doctype html><meta charset='utf-8'>"
                "<body style='background:#061634;color:#e2e8f0;"
                "font-family:Inter,sans-serif;padding:2rem'><h1>Freeda Home</h1>"
                "<p>workspace_home.html is missing.</p></body>")
    return _HOME_PAGE


_LEVEL_STYLE = {
    "info": ("bg-[#38bdf8]", "bg-sky-500/15 border border-sky-400/30 text-sky-300"),
    "success": ("bg-emerald-400", "bg-emerald-500/15 border border-emerald-400/30 text-emerald-400"),
    "warning": ("bg-amber-400", "bg-amber-500/15 border border-amber-400/30 text-amber-300"),
    "critical": ("bg-rose-400", "bg-rose-500/15 border border-rose-400/30 text-rose-300"),
}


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
    dot, tag_cls = _LEVEL_STYLE.get(level, _LEVEL_STYLE["info"])
    read = not bool(item.get("unread"))
    title = _html.escape(str(item.get("title") or ""))
    body = _html.escape(str(item.get("body") or ""))
    source = _html.escape(str(item.get("source") or "")) or level.capitalize()
    when = _html.escape(_relative_age(now - float(item.get("created") or now)))
    nid = _html.escape(str(item.get("id") or ""))
    return (
        '<div data-notif-id="' + nid + '" data-notif-unread="'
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


# ---------------------------------------------------------------------------
# Home inbox (``FREEDA_HOME_INBOX``)
#
# ``home_html()`` renders from this cache so the UI thread never calls Gmail;
# ``WorkspaceApi.inbox_refresh()`` (the card's Refresh, on a bridge thread) is
# the only writer. The flag is off by default, so the card keeps its demo body.
# ---------------------------------------------------------------------------
_INBOX_LOCK = threading.Lock()
_INBOX_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_INBOX_TTL = 120.0
# The expandable list (§13): the newest messages across sources, unread first
# then read. `_INBOX_PREVIEW` show in the mini card; the rest sit behind
# "Show more" up to `_INBOX_EXPANDED`. `_INBOX_FETCH` is the newest fetched per
# source, and `_INBOX_QUERY` reads the inbox (read + unread) so the expanded view
# can include the newest read mail.
_INBOX_PREVIEW = 5
_INBOX_EXPANDED = 15
_INBOX_FETCH = 15
_INBOX_QUERY = "in:inbox"

# The Outlook leg of the same card (scope §12): its own cache + TTL, merged in
# only when both FREEDA_HOME_INBOX and FREEDA_OFFICE_365 are on.
_OUTLOOK_INBOX_LOCK = threading.Lock()
_OUTLOOK_INBOX_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_OUTLOOK_INBOX_TTL = 120.0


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
                     + (" inbox-extra hidden" if i >= _INBOX_PREVIEW else "")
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
    if not gmail_inbox.enabled():
        return {"mode": "demo", "badge": "3 Unread", "rows": "", "refresh": "0", "more": ""}

    now = time.time()
    use_outlook = outlook_inbox.enabled()
    gmail_ready = gmail_inbox.available()
    outlook_ready = use_outlook and outlook_inbox.available()
    if not gmail_ready and not outlook_ready:
        hint = gmail_inbox.setup_hint() or "Gmail is not connected."
        return {"mode": "live", "badge": "Not set up",
                "rows": _inbox_note_html(hint), "refresh": "0", "more": ""}

    gmail_rows: list[dict[str, Any]] = []
    outlook_rows: list[dict[str, Any]] = []
    notes: list[str] = []
    stale = False
    cold = False

    if gmail_ready:
        with _INBOX_LOCK:
            snap = dict(_INBOX_CACHE)
        grown = list(snap.get("rows") or [])
        gerr = str(snap.get("error") or "")
        gmail_rows = grown
        gcold = snap.get("status") != "ready"
        cold = cold or gcold
        stale = stale or gcold or (now - float(snap.get("at") or 0.0)) >= _INBOX_TTL
        if gerr and grown:
            notes.append("Gmail refresh failed: " + gerr)
        elif gerr:
            notes.append(gmail_inbox.error_note(gerr))
    else:
        notes.append(gmail_inbox.setup_hint() or "Gmail is not connected.")

    if outlook_ready:
        with _OUTLOOK_INBOX_LOCK:
            osnap = dict(_OUTLOOK_INBOX_CACHE)
        orows = list(osnap.get("rows") or [])
        oerr = str(osnap.get("error") or "")
        outlook_rows = orows
        ocold = osnap.get("status") != "ready"
        cold = cold or ocold
        stale = stale or ocold or (now - float(osnap.get("at") or 0.0)) >= _OUTLOOK_INBOX_TTL
        if oerr and orows:
            notes.append("Outlook refresh failed: " + oerr)
        elif oerr:
            notes.append("Could not read Outlook: " + oerr)
    elif use_outlook:
        notes.append(outlook_inbox.setup_hint() or "Outlook is not connected.")

    rows = _merge_inbox_sources([gmail_rows, outlook_rows], _INBOX_EXPANDED)
    unread_shown = sum(1 for r in rows if not r.get("read"))
    refresh = "1" if (stale or cold) else "0"

    if rows:
        body = _inbox_rows_html(rows, now) + "".join(_inbox_note_html(n) for n in notes)
        badge = f"{unread_shown} unread" if unread_shown else "Recent"
        more = _inbox_more_html() if len(rows) > _INBOX_PREVIEW else ""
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
        rows, error = gmail_inbox.fetch(limit=_INBOX_FETCH, query=_INBOX_QUERY)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _INBOX_LOCK:
        previous = list(_INBOX_CACHE.get("rows") or [])
        keep = bool(error) and not rows and bool(previous)
        _INBOX_CACHE.update({"at": time.time(), "rows": previous if keep else rows,
                             "error": error, "status": "ready"})
        return dict(_INBOX_CACHE)


def _outlook_inbox_fetch() -> dict[str, Any]:
    """Read the Outlook inbox into its cache (bridge thread only)."""
    try:
        rows, error = outlook_inbox.fetch(limit=_INBOX_FETCH)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _OUTLOOK_INBOX_LOCK:
        _OUTLOOK_INBOX_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                     "status": "ready"})
        return dict(_OUTLOOK_INBOX_CACHE)


_OUTLOOK_CAL_LOCK = threading.Lock()
_OUTLOOK_CAL_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_OUTLOOK_CAL_TTL = 120.0


def _outlook_calendar_state() -> dict[str, Any]:
    """Today's Outlook events from the cache: the rows and whether to refresh."""
    if not (m365_session.enabled() and m365_session.available()):
        return {"rows": [], "refresh": "0"}
    with _OUTLOOK_CAL_LOCK:
        snap = dict(_OUTLOOK_CAL_CACHE)
    fresh = (snap.get("status") == "ready"
             and (time.time() - float(snap.get("at") or 0.0)) < _OUTLOOK_CAL_TTL)
    return {"rows": list(snap.get("rows") or []), "refresh": "0" if fresh else "1"}


def _outlook_calendar_fetch() -> dict[str, Any]:
    """Read today's Outlook events into the cache (bridge thread only)."""
    import datetime as _dt

    today = _dt.date.today().isoformat()
    try:
        rows, error = m365_calendar.fetch_events(today, today, limit=50)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _OUTLOOK_CAL_LOCK:
        _OUTLOOK_CAL_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                   "status": "ready"})
        return dict(_OUTLOOK_CAL_CACHE)


def _outlook_calendar_row(row: dict[str, Any]) -> dict[str, Any]:
    """One Outlook event as a widget row (kind 'outlook')."""
    detail = " · ".join(t for t in (str(row.get("location") or ""),
                                    "Teams" if row.get("teams") else "") if t)
    return {"kind": "outlook", "id": str(row.get("id") or ""),
            "title": str(row.get("subject") or "(no subject)"),
            "start": int(row.get("start") or 0), "end": int(row.get("end") or 0),
            "all_day": bool(row.get("all_day")), "detail": detail, "notes": ""}


def _google_calendar_row(row: dict[str, Any]) -> dict[str, Any]:
    """One Google Calendar event as a widget row (kind 'google')."""
    detail = " · ".join(t for t in (str(row.get("location") or ""),
                                    "Google Meet" if row.get("meet") else "") if t)
    return {"kind": "google", "id": str(row.get("id") or ""),
            "title": str(row.get("subject") or "(no subject)"),
            "start": int(row.get("start") or 0), "end": int(row.get("end") or 0),
            "all_day": bool(row.get("all_day")), "detail": detail, "notes": ""}


_GOOGLE_CAL_LOCK = threading.Lock()
_GOOGLE_CAL_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_GOOGLE_CAL_TTL = 120.0


def _google_calendar_state() -> dict[str, Any]:
    """Today's Google Calendar events from the cache: the rows and whether to refresh."""
    if not (google_calendar.enabled() and google_calendar.available()):
        return {"rows": [], "refresh": "0"}
    with _GOOGLE_CAL_LOCK:
        snap = dict(_GOOGLE_CAL_CACHE)
    fresh = (snap.get("status") == "ready"
             and (time.time() - float(snap.get("at") or 0.0)) < _GOOGLE_CAL_TTL)
    return {"rows": list(snap.get("rows") or []), "refresh": "0" if fresh else "1"}


def _google_calendar_fetch() -> dict[str, Any]:
    """Read today's Google Calendar events into the cache (bridge thread only)."""
    import datetime as _dt

    today = _dt.date.today().isoformat()
    try:
        rows, error = google_calendar.fetch_events(today, today, limit=50)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _GOOGLE_CAL_LOCK:
        _GOOGLE_CAL_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                  "status": "ready"})
        return dict(_GOOGLE_CAL_CACHE)


def _human_due(epoch: Any) -> str:
    import time as _time
    try:
        ts = int(epoch)
    except (TypeError, ValueError):
        return ""
    return _time.strftime("%a %d %b, %H:%M", _time.localtime(ts))


def _tasks_html() -> dict[str, Any]:
    """The task planner's fragments for the Home tasks widget.

    Returns the goal cards, each group's rows, the counts the badge/filters show
    and the "N open" label. Any failure returns empty fragments so the Home view
    still renders.
    """
    import html as _html
    import time

    empty = {"counts": {"all": 0, "open": 0, "freeda": 0, "me": 0, "overdue": 0,
                        "goals": 0},
             "goals": "", "freeda": "", "me": "", "goal_options": "",
             "ak5_board": ""}
    try:
        from freeda_core import tasks as store

        counts = store.summary()
        goal_rows = store.goals()
        grouped = store.groups()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return empty

    ak5_board = ""
    try:
        from freeda_core import ak5
        if ak5.enabled():
            board_counts = ak5.board_counts()
            ak5_board = (
                '<div class="mt-3 p-2.5 rounded bg-[#091128]/90 border border-[#1e294f]">'
                '<div class="flex items-center justify-between gap-2">'
                '<span class="text-[11px] font-semibold uppercase tracking-wider text-sky-300">'
                'AK5 board · ' + _html.escape(ak5.default_board()) + '</span>'
                '<span class="text-[10px] font-mono text-[#7f8ca8]">Snapshot · read only</span>'
                '</div><div class="mt-1.5 flex flex-wrap gap-3 text-[11px] text-[#94a3b8]">'
                '<span>Assigned ' + str(board_counts["assigned"]) + '</span>'
                '<span>Blocked ' + str(board_counts["blocked"]) + '</span>'
                '<span>Awaiting review ' + str(board_counts["awaiting_review"]) + '</span>'
                '</div></div>')
    except Exception:  # noqa: BLE001 - optional board must not break Home
        pass

    now = time.time()

    def tag(task: dict) -> str:
        if task.get("status") == "done":
            return "bg-[#131c3d] border border-[#2b3867] text-[#94a3b8]", "Done"
        due = task.get("due")
        if due is not None and float(due) <= now:
            return "bg-amber-500/15 border border-amber-400/30 text-amber-300", "Overdue"
        if due is not None:
            return "bg-sky-500/15 border border-sky-400/30 text-sky-300", _human_due(due)
        return "bg-indigo-500/15 border border-indigo-400/30 text-indigo-300", \
            str(task.get("cadence") or "once").capitalize()

    def row_html(task: dict) -> str:
        tid = _html.escape(str(task.get("id") or ""))
        title = _html.escape(str(task.get("title") or ""))
        done = task.get("status") == "done"
        cls, when = tag(task)
        other = "freeda" if task.get("assignee") == "me" else "me"
        notes = _html.escape(str(task.get("notes") or ""))
        ticket = _html.escape(str(task.get("ticket") or ""), quote=True)
        ticket_badge = ('<span class="px-1.5 py-0.5 rounded bg-sky-500/10 border '
                        'border-sky-400/25 text-sky-300 text-[10px] font-mono">'
                        + ticket + '</span>') if ticket else ""
        return (
            '<div class="plan-task-row py-2.5" data-task-id="' + tid
            + '" data-task-done="' + ("true" if done else "false") + '">'
            '<div class="flex items-center justify-between gap-2">'
            '<label class="flex items-center gap-2.5 min-w-0 cursor-pointer select-none">'
            '<input type="checkbox" class="task-checkbox w-4 h-4 rounded border-[#475569] '
            'bg-[#091128] text-sky-500 focus:ring-0 cursor-pointer"'
            + (" checked" if done else "") + ' />'
            '<span class="task-title text-[13.5px] font-normal text-[#f8fafc] truncate'
            + (" line-through text-[#64748b]" if done else "") + '">' + title + '</span></label>'
            '<div class="flex items-center gap-1.5 shrink-0">'
            '<span class="task-tag px-2 py-0.5 rounded ' + cls + ' text-[10px] font-mono">'
            + when + '</span>'
            + ticket_badge +
            '<button type="button" class="task-assign-btn px-1.5 py-0.5 rounded btn-secondary '
            'text-[10px] cursor-pointer" data-task-assign="' + other
            + '" title="Assign to ' + other + '">→ ' + other.capitalize() + '</button>'
            '<button type="button" class="task-delete-btn px-1.5 py-0.5 rounded btn-secondary '
            'text-[10px] cursor-pointer" title="Delete task">×</button>'
            '</div></div>'
            + ('<div class="mt-1 pl-6 text-[11px] text-[#7f8ca8]">' + notes + '</div>'
               if notes else "")
            + '</div>'
        )

    def group_html(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return '<p class="py-3 text-xs text-[#7f8ca8]">Nothing here yet.</p>'
        return "".join(row_html(t) for t in rows[:12])

    def goal_html(goal: dict[str, Any]) -> str:
        gid = _html.escape(str(goal.get("id") or ""))
        title = _html.escape(str(goal.get("title") or ""))
        total = int(goal.get("total") or 0)
        done = int(goal.get("done") or 0)
        pct = int(round((done / total) * 100)) if total else 0
        due = (", due " + _html.escape(_human_due(goal["due"]))) if goal.get("due") else ""
        return (
            '<div class="goal-row p-2.5 rounded bg-[#091128]/90 border border-[#1e294f]" '
            'data-goal-id="' + gid + '">'
            '<div class="flex items-center justify-between gap-2">'
            '<span class="text-[12.5px] font-medium text-[#f8fafc] truncate">' + title + '</span>'
            '<button type="button" class="goal-delete-btn px-1.5 py-0.5 rounded btn-secondary '
            'text-[10px] cursor-pointer" title="Delete goal">×</button></div>'
            '<div class="mt-1.5 h-1.5 rounded bg-[#0c1530] overflow-hidden">'
            '<div class="h-full bg-sky-500" style="width:' + str(pct) + '%"></div></div>'
            '<div class="mt-1 flex items-center justify-between text-[10px] font-mono">'
            '<span class="text-indigo-300">' + _html.escape(str(goal.get("kind") or ""))
            + ' · ' + str(done) + '/' + str(total) + ' done</span>'
            '<span class="text-[#7f8ca8]">' + due.lstrip(", ") + '</span></div></div>'
        )

    fragment = {
        "counts": counts,
        "freeda": group_html(grouped.get("freeda", [])),
        "me": group_html(grouped.get("me", [])),
        "goals": ("".join(goal_html(g) for g in goal_rows[:6]) if goal_rows else
                  '<p class="py-2 text-xs text-[#7f8ca8]">No goals yet.</p>'),
        "goal_options": "".join(
            '<option value="' + _html.escape(str(g["id"]), quote=True) + '">'
            + _html.escape(str(g["title"])) + '</option>' for g in goal_rows),
        "ak5_board": ak5_board,
    }
    return fragment


def _brief_card_html() -> str:
    """The Home daily-brief card: today's saved brief (``FREEDA_DAILY_BRIEF``).

    Read-only and never touches the network: it shows what the 08:00 loop already
    wrote, or nothing when the feature is off or no brief exists yet.
    """
    import html as _html

    try:
        from freeda_core import brief

        if not brief.enabled():
            return ""
        saved = brief.read()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return ""
    if not saved:
        return ""
    day = _html.escape(str(saved.get("day") or ""))
    body = _html.escape(str(saved.get("text") or ""))
    return (
        '<article class="cos-card p-5">'
        '<div class="flex items-center justify-between gap-2">'
        '<span class="text-[11px] font-semibold uppercase tracking-wider text-sky-300">'
        'Daily brief</span>'
        '<span class="text-[10px] font-mono text-[#7f8ca8]">' + day + '</span>'
        '</div>'
        '<pre class="mt-2 whitespace-pre-wrap text-[12px] leading-relaxed '
        'text-[#cbd5e1] font-sans">' + body + '</pre></article>')


def _calendar_html() -> dict[str, Any]:
    """The Calendar & Meetings widget: today's agenda and its badge/date.

    Events come from the calendar store; due reminders and open tasks with a due
    time today appear in the same list (read at render time, not copied).
    """
    import html as _html
    import time

    empty = {"rows": '<p class="py-3 text-xs text-[#7f8ca8]">Nothing scheduled today.</p>',
             "badge": "Nothing today", "date": "", "refresh": "0"}
    try:
        from freeda_core import calendar as store

        rows = store.today()
        date_label = time.strftime("%a, %b %d")
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return empty

    now = time.time()
    next_event = next((r["id"] for r in rows
                       if r["kind"] == "event" and int(r["start"]) >= now), None)

    def when(row: dict[str, Any]) -> str:
        if row.get("all_day"):
            return "All day"
        return time.strftime("%H:%M", time.localtime(int(row["start"])))

    def details(row: dict[str, Any]) -> str:
        bits = []
        if row.get("end") and not row.get("all_day"):
            bits.append(when(row) + " – " + time.strftime(
                "%H:%M", time.localtime(int(row["end"]))))
        if row.get("detail"):
            bits.append(str(row["detail"]))
        return " · ".join(bits)

    def row_html(row: dict[str, Any]) -> str:
        kind = row["kind"]
        cid = _html.escape(str(row.get("id") or ""))
        title = _html.escape(str(row.get("title") or ""))
        chip = {
            "event": "bg-sky-500/15 border border-sky-400/30 text-sky-300",
            "reminder": "bg-amber-500/15 border border-amber-400/30 text-amber-300",
            "task": "bg-emerald-500/15 border border-emerald-400/30 text-emerald-300",
            "outlook": "bg-violet-500/15 border border-violet-400/30 text-violet-300",
            "google": "bg-rose-500/15 border border-rose-400/30 text-rose-300",
        }[kind]
        time_cls = ("text-sky-300" if kind == "event"
                    else "text-amber-300" if kind == "reminder"
                    else "text-emerald-300" if kind == "task"
                    else "text-violet-300" if kind == "outlook" else "text-rose-300")
        next_chip = ('<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 border '
                     'border-emerald-400/30 text-[10px] font-mono text-emerald-400 shrink-0">'
                     'Next</span>' if row["id"] == next_event else "")
        actions = ""
        if kind == "event" and row.get("notes"):
            actions += ('<button type="button" class="meeting-prep-btn px-2.5 py-1.5 rounded '
                        'btn-secondary text-xs font-medium cursor-pointer" data-meeting-prep="'
                        + _html.escape(title, quote=True) + '" data-meeting-notes="'
                        + _html.escape(str(row["notes"]), quote=True) + '">Prep Brief</button>')
        if kind == "event":
            actions += ('<button type="button" class="cal-delete-btn px-2 py-1 rounded '
                        'btn-secondary text-[11px] cursor-pointer" title="Delete event">×</button>')
        return (
            '<div class="cal-row py-3 first:pt-0 flex flex-col sm:flex-row sm:items-center '
            'justify-between gap-3" data-cal-id="' + cid + '" data-cal-kind="' + kind + '">'
            '<div class="flex items-start gap-3 min-w-0">'
            '<div class="px-2.5 py-1 rounded bg-[#091128] border border-[#1e294f] text-xs '
            'font-mono shrink-0 ' + time_cls + '">' + when(row) + '</div>'
            '<div class="min-w-0"><div class="flex items-center gap-2">'
            '<span class="text-[14px] font-medium text-[#f8fafc] truncate">' + title + '</span>'
            '<span class="px-1.5 py-0.5 rounded ' + chip + ' text-[10px] font-mono shrink-0">'
            + kind.capitalize() + '</span>' + next_chip + '</div>'
            '<p class="mt-0.5 text-xs text-[#7f8ca8] truncate">' + details(row) + '</p>'
            '</div></div>'
            '<div class="flex items-center gap-2 shrink-0">' + actions + '</div>'
            '</div>'
        )

    outlook = _outlook_calendar_state()
    google = _google_calendar_state()
    rows = (rows + [_outlook_calendar_row(r) for r in outlook["rows"]]
            + [_google_calendar_row(r) for r in google["rows"]])
    refresh = "1" if (outlook["refresh"] == "1" or google["refresh"] == "1") else "0"

    return {
        "rows": "".join(row_html(r) for r in rows[:16]),
        "badge": f"{len(rows)} today" if rows else "Nothing today",
        "date": date_label,
        "refresh": refresh,
    }


def _home_orb_page() -> str:
    """The mini orb's orb-only page, base64 for the Home card's orb iframe.

    ``home_html()`` puts this in a ``data-`` attribute; the page's own script
    decodes it into the iframe's ``srcdoc``, so the launcher orb and the Home
    card orb are one implementation (``mini_orb.ORBCARD_PAGE``). Base64 keeps a
    script document out of the HTML text (the page has no prompt box), and the
    attribute stays inert. Empty when the launcher module is unavailable, so the
    Home view still renders without its orb.
    """
    import base64

    try:
        from freeda_app.surfaces import mini_orb

        return base64.b64encode(mini_orb.ORBCARD_PAGE.encode("utf-8")).decode("ascii")
    except Exception:  # noqa: BLE001 - the Home view must render without the orb
        return ""


def _reminders_html() -> tuple[str, int]:
    """The Reminders widget's rows and due count, from the owner's reminders."""
    import html as _html
    import time

    try:
        from freeda_core import reminders as store

        rows = store.items()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return "", 0
    if not rows:
        return '<p class="py-3 text-xs text-[#7f8ca8]">No reminders yet.</p>', 0
    now = time.time()
    due_count = sum(1 for item in rows if not item.get("done"))
    parts = []
    for item in rows:
        rid = _html.escape(str(item.get("id") or ""))
        text = _html.escape(str(item.get("text") or ""))
        source = _html.escape(str(item.get("source") or "")) or "Freeda reminder"
        done = bool(item.get("done"))
        due = float(item.get("due") or 0)
        overdue = (not done) and due <= now
        if done:
            tag_cls = "bg-[#131c3d] border border-[#2b3867] text-[#cbd5e1]"
            when = "Done"
        elif overdue:
            tag_cls = "bg-amber-500/15 border border-amber-400/30 text-amber-300"
            when = "Overdue"
        else:
            tag_cls = "bg-sky-500/15 border border-sky-400/30 text-sky-300"
            when = _html.escape(_human_due(due))
        parts.append(
            '<div data-reminder-id="' + rid + '" data-reminder-done="'
            + ("true" if done else "false") + '" class="reminder-row py-3 flex items-center '
            'justify-between gap-3' + (" opacity-60" if done else "") + '">'
            '<label class="flex items-start gap-3 min-w-0 cursor-pointer select-none">'
            '<input type="checkbox" class="reminder-checkbox mt-0.5 w-4 h-4 rounded border-[#475569] '
            'bg-[#091128] text-sky-500 focus:ring-0 cursor-pointer"' + (" checked" if done else "")
            + ' /><div class="min-w-0"><div class="reminder-title text-[13.5px] font-medium text-[#f8fafc] '
            'truncate' + (" line-through text-[#64748b]" if done else "") + '">' + text + '</div>'
            '<div class="text-xs text-[#7f8ca8] truncate">' + source + '</div></div></label>'
            '<div class="flex items-center gap-2 shrink-0">'
            f'<span class="reminder-time-tag px-2 py-0.5 rounded {tag_cls} text-[11px] font-mono">{when}</span>'
            '<button type="button" class="reminder-snooze-btn px-2 py-0.5 rounded btn-secondary text-[11px] '
            'cursor-pointer" title="Snooze 1 hour">+1h</button></div></div>'
        )
    return "\n".join(parts), due_count


_CAREER_STATE_STYLE = {
    "applied":     ("bg-emerald-500/15 border border-emerald-400/30 text-emerald-300", "applied"),
    "tailored":    ("bg-emerald-500/15 border border-emerald-400/30 text-emerald-300", "tailored"),
    "shortlisted": ("bg-sky-500/15 border border-sky-400/30 text-sky-300", "shortlisted"),
    "briefed":     ("bg-indigo-500/15 border border-indigo-400/30 text-indigo-300", "briefed"),
    "failed":      ("bg-red-500/15 border border-red-400/30 text-red-300", "failed"),
    "new":         ("bg-amber-500/15 border border-amber-400/30 text-amber-300", "new"),
}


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
        chip_cls, _ = _CAREER_STATE_STYLE.get(state, _CAREER_STATE_STYLE["new"])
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
        chip_cls, state_txt = _CAREER_STATE_STYLE.get(state, _CAREER_STATE_STYLE["new"])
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


def _bootstrap_tools() -> list[dict[str, Any]]:
    """Fallback tool list for the UI, built from ``freeda_tools.json``.

    The live list (discovered ∩ allowed) arrives from the bridge; this only
    fills the gap before that first response and in mock mode. Deriving it from
    the config keeps the page in step with whatever the user has edited.
    """
    try:
        from freeda_app.runtime import context as ctx

        ctx.reload_tool_config()
        membership: dict[str, set[str]] = {}
        for mode in ctx.VISIBLE_MODES:
            names = ctx.MODE_TOOL_NAMES.get(mode)
            if names is None:
                continue
            for name in names:
                membership.setdefault(name, set()).add(mode)
        every = set(membership) | set(ctx.TOOL_META)
        if ctx.MODE_TOOL_NAMES.get("work") is None:
            for name in every:
                membership.setdefault(name, set()).add("work")
        out: list[dict[str, Any]] = []
        for name in sorted(every):
            meta = ctx.TOOL_META.get(name, {})
            out.append({
                "name": name,
                "cmd": meta.get("cmd", ""),
                "desc": meta.get("desc", ""),
                "source": meta.get("source", ""),
                "modes": sorted(membership.get(name, set())),
            })
        return out
    except Exception as exc:  # pragma: no cover - page must still load
        print(f"[workspace] tool bootstrap failed: {exc}", flush=True)
        return []


def _inject_tools(html: str) -> str:
    """Replace the ``/*FREEDA_TOOLS*/[]`` placeholder with the config-derived list."""
    payload = json.dumps(_bootstrap_tools())
    return html.replace("/*FREEDA_TOOLS*/[]", payload, 1)


def _embed_ide(html: str) -> str:
    """Inline the IDE page into a hidden textarea; the overlay iframe loads it on demand."""
    import html as _html

    try:
        from freeda_app.surfaces import ide

        source = _html.escape(ide.PAGE, quote=False)
    except Exception as exc:  # pragma: no cover - the workspace must still load
        print(f"[workspace] IDE page unavailable: {exc}", flush=True)
        source = ""
    return html.replace("__FREEDA_IDE_PAGE__", source, 1)


PAGE = _embed_ide(_inject_tools(_embed_avatar(_embed_face(PAGE))))


def _enable_turn_recovery_page(html: str) -> str:
    """Install the recovery block (default off, behind FREEDA_TURN_RECOVERY_UI).

    The card starts with Continue and Retry greyed out; a status check swaps in
    the same block with them enabled once the host confirms the previous turn
    stopped.
    """
    try:
        from freeda_app.runtime import turn_recovery

        if not turn_recovery.enabled():
            return html
        from freeda_app.runtime.turn_recovery_component import extra_actions_css, recovery_action_script

        html = html.replace("</style>", extra_actions_css() + "\n</style>", 1)
        host = "window.FREEDA_TURN_RECOVERY_ENABLED = true;\n" + recovery_action_script() + r"""
        window.addEventListener('freeda:recovery-action', async function (event) {
          const detail = event.detail || {};
          const action = detail.action;
          const turnId = detail.turnId;
          if (!action || !turnId) return;
          const button = Array.from(document.querySelectorAll('[data-recovery-action="' + action + '"]'))
            .find((item) => item.dataset.turnId === turnId);
          if (!button || button.disabled) return;
          const block = button.closest('.freeda-extra-actions');
          const status = block && block.querySelector('.freeda-extra-actions__state');
          button.disabled = true;
          if (status) {
            status.textContent = action === 'check_status'
              ? 'Checking the saved turn status...'
              : 'Starting the next turn...';
          }
          try {
            const result = await bridgeCall('turn_recovery_action', turnId, action);
            // A status check swaps the whole block so the newly allowed
            // buttons arrive enabled, carrying the state line the host chose.
            if (action === 'check_status' && result && result.html && block) {
              const parent = block.parentElement;
              block.outerHTML = result.html;
              if (window.FreedaRecoveryDecorate && parent)
                window.FreedaRecoveryDecorate(parent);
              return;
            }
            if (result && result.started) {
              // The new turn's own events take over from here.
              if (block) block.remove();
              return;
            }
            if (status) status.textContent = (result && result.message) || 'That action could not run.';
          } catch (_) {
            if (status) status.textContent = 'That action could not run.';
          } finally {
            button.disabled = false;
          }
        });
        """
        # Put the optional handler before the page's main inline script. The
        # main script remains the last block (used by diagnostics and tests),
        # and its later bridge definitions are ready before a user can click.
        main_script = html.rfind("<script>")
        if main_script >= 0:
            return (html[:main_script] + "<script>" + host + "</script>\n"
                    + html[main_script:])
        return html.replace("</body>", "<script>" + host + "</script>\n</body>", 1)
    except Exception as exc:  # pragma: no cover - optional UI must never block startup
        print(f"[workspace] recovery UI unavailable: {type(exc).__name__}", flush=True)
        return html


PAGE = _enable_turn_recovery_page(PAGE)


# ---------------------------------------------------------------------------
# Python Bridge (JS -> Python)
# ---------------------------------------------------------------------------
class _OpenCodeTransportError(RuntimeError):
    """An HTTP or connection failure talking to the OpenCode API.

    ``status`` is the HTTP status code, or 0 when the request never got a
    response (timeout, refused connection, reset). ``transient`` marks the
    failures worth retrying: 5xx responses and dropped connections.
    """

    def __init__(self, message: str, *, status: int = 0, transient: bool = True) -> None:
        super().__init__(message)
        self.status = status
        self.transient = transient


_OC_ERROR_TITLES = (
    ("provider.quota", "Usage limit reached"),
    ("provider.free-limit", "Usage limit reached"),
    ("provider.rate", "Rate limited by provider"),
    ("provider.auth", "Provider rejected the credentials"),
    ("provider.transport", "Network error talking to the provider"),
    ("provider.content-filter", "Response blocked by the provider"),
    ("provider.context", "Context window exceeded"),
    ("provider", "Provider error"),
    ("tool", "Tool error"),
)


def _oc_error_text(value: Any) -> str:
    """A readable message from an OpenCode error value (str, dict or None)."""
    if isinstance(value, dict):
        message = value.get("message")
        if not message:
            body = value.get("response", {}).get("body") if isinstance(value.get("response"), dict) else None
            try:
                inner = json.loads(body) if isinstance(body, str) else None
                inner = inner.get("error") if isinstance(inner, dict) else None
                message = inner.get("message") if isinstance(inner, dict) else None
            except ValueError:
                message = None
        value = message or value.get("type") or value.get("name") or json.dumps(value, default=str)
    return str(value or "").strip()


def _oc_model_label(model: Any) -> str:
    if not isinstance(model, dict):
        return ""
    model_id = str(model.get("id") or model.get("modelID") or "")
    provider = str(model.get("providerID") or "")
    return f"{provider}/{model_id}" if provider and model_id else model_id


def _oc_model(model: Any) -> dict[str, str]:
    """Normalise the two OpenCode model shapes ({id, providerID} / {modelID, providerID})."""
    if not isinstance(model, dict):
        return {}
    model_id = str(model.get("id") or model.get("modelID") or "")
    if not model_id:
        return {}
    variant = str(model.get("variant") or "")
    return {"id": model_id, "provider": str(model.get("providerID") or ""),
            "variant": "" if variant == "default" else variant}


def _oc_error_item(error: Any, retry: Any = None) -> dict[str, Any]:
    """Transcript item for an OpenCode error: an ``error`` card, or a softer
    ``notice`` when the run was interrupted on purpose."""
    etype = str(error.get("type") or "") if isinstance(error, dict) else ""
    message = _oc_error_text(error) or "Unknown error"
    if etype == "aborted":
        return {"kind": "notice", "tone": "warn", "icon": "circle-stop",
                "label": "Interrupted",
                "detail": "" if message in ("Step interrupted", "aborted") else message}
    title = next((t for prefix, t in _OC_ERROR_TITLES if etype.startswith(prefix)), "Error")
    bits = [etype] if etype else []
    status = error.get("status") if isinstance(error, dict) else None
    if isinstance(status, int) and status >= 400:
        bits.append(f"HTTP {status}")
    if isinstance(retry, dict):
        try:
            bits.append(f"gave up after {int(retry.get('attempt') or 0)} attempts")
        except (TypeError, ValueError):
            pass
    return {"kind": "error", "title": title, "message": message, "meta": " · ".join(bits)}


def _oc_synthetic_notice(text: Any) -> Optional[dict[str, Any]]:
    """Synthetic messages worth surfacing (recoveries), skipping injected context."""
    text = str(text or "").strip()
    if not text or text.startswith("<") or text.startswith("Instructions from"):
        return None
    restarted = "server restarted" in text.lower()
    return {"kind": "notice", "tone": "warn" if restarted or "interrupted" in text.lower() else "info",
            "icon": "rotate-ccw", "label": "Server restarted · resumed" if restarted else "Resumed",
            "detail": text[:400]}


def _oc_compaction_item(data: dict[str, Any], text: Any = None) -> dict[str, Any]:
    tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    bits = [str(data.get("reason") or "")]
    label = _oc_model_label(data.get("model"))
    if label:
        bits.append(label)
    try:
        if int(tokens.get("output") or 0):
            bits.append(f"{int(tokens['output'])} tok summary")
    except (TypeError, ValueError):
        pass
    summary = text if isinstance(text, str) else data.get("summary")
    return {"kind": "compaction", "summary": summary if isinstance(summary, str) else "",
            "meta": " · ".join(b for b in bits if b)}


class _OpenCodeProjectService:
    """Read OpenCode's project registry through its local HTTP API.

    OpenCode v2 serves JSON under ``/api``. Freeda normally talks to the server
    it starts itself (``freeda power up`` -> ``opencode serve``, whose URL and
    password arrive as ``FREEDA_OPENCODE_SERVER_URL`` /
    ``FREEDA_OPENCODE_PASSWORD``); failing that it falls back to OpenCode's
    background service (``opencode service``) and its password in
    ``~/.config/opencode/service.json``. Every ``/api`` route requires HTTP
    Basic auth, and there is no "/project/current" endpoint: the active project
    is whichever one has the most recent ``time.active`` stamp.
    """

    _PROJECTS_PATH = "/api/project"
    _SESSIONS_PATH = "/api/session"
    _EVENTS_PATH = "/api/event"
    # ``/api/session`` answers one page (50 rows by default) plus a
    # ``cursor.next``. Asking for a bigger page covers most histories, and the
    # cursor is followed for the rest, so no project is ever listed as empty
    # just because its sessions fell off the first page.
    _SESSIONS_PAGE = 200
    _SESSIONS_MAX_PAGES = 40
    # A long session can hold thousands of message records. The transcript is a
    # read-only replay, so it pages by messages: the newest page on open, older
    # pages on scroll-up. Pages prefer to start at a user message (so a reply
    # is not split) but still chunk a single very long assistant run.
    _TRANSCRIPT_TURNS = 8  # recent user turns shown per transcript page

    def __init__(self) -> None:
        self._configured_url = os.environ.get("FREEDA_OPENCODE_SERVER_URL", "").strip().rstrip("/")
        self._background: Optional[tuple[str, dict[str, str]]] = None
        self._base_url: Optional[str] = None
        self._lock = threading.RLock()
        self._transcript_cache: dict[str, dict[str, Any]] = {}
        self._transcript_lock = threading.Lock()  # guards the lock table only
        self._transcript_locks: dict[str, threading.RLock] = {}

    # -- server discovery --------------------------------------------------
    @staticmethod
    def _opencode_bin() -> Optional[str]:
        """Absolute path to the opencode CLI, tolerating a minimal PATH.

        Freeda is often launched from Finder/launchd, which does not include
        ``~/.local/bin`` or Homebrew in ``PATH``.
        """
        found = shutil.which("opencode")
        if found:
            return found
        for candidate in (
            Path.home() / ".local" / "bin" / "opencode",
            Path("/opt/homebrew/bin/opencode"),
            Path("/usr/local/bin/opencode"),
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return None

    @staticmethod
    def _status_url(executable: str) -> Optional[str]:
        """URL of the running background service, or None when it is stopped."""
        try:
            result = subprocess.run(
                [executable, "service", "status"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except Exception:
            return None
        for token in (result.stdout or "").split():
            if token.startswith("http://") or token.startswith("https://"):
                return token.rstrip("/")
        return None

    def _service_url(self) -> str:
        """Resolve the base URL of OpenCode's API server."""
        if self._configured_url:
            return self._configured_url

        executable = self._opencode_bin()
        if executable is None:
            raise RuntimeError(
                "OpenCode CLI not found. Install OpenCode, or point Freeda at a "
                "running server with FREEDA_OPENCODE_SERVER_URL."
            )

        url = self._status_url(executable)
        if url is None:
            # The background service is stopped; ask OpenCode to start it.
            try:
                subprocess.run(
                    [executable, "service", "start"],
                    capture_output=True, text=True, timeout=30, check=False,
                )
            except Exception:
                pass
            url = self._status_url(executable)
        if url is None:
            raise RuntimeError(
                "OpenCode's background service is not running. Start it with "
                "`opencode service start`, or set FREEDA_OPENCODE_SERVER_URL."
            )
        return url

    def _ensure_server(self) -> str:
        with self._lock:
            if self._base_url is None:
                self._base_url = self._service_url()
            return self._base_url

    def _invalidate(self) -> None:
        with self._lock:
            self._base_url = None

    # -- auth / transport --------------------------------------------------
    def _service_password(self) -> str:
        # FREEDA_OPENCODE_PASSWORD is set by `freeda wake` for the server Freeda
        # runs itself; it takes precedence over the background service's secret.
        for key in ("FREEDA_OPENCODE_PASSWORD", "OPENCODE_SERVER_PASSWORD"):
            password = os.environ.get(key, "").strip()
            if password:
                return password
        # Otherwise the background service stores its shared password here.
        path = Path.home() / ".config" / "opencode" / "service.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return ""
        if isinstance(data, dict):
            return str(data.get("password") or "")
        return ""

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        password = self._service_password()
        if password:
            username = os.environ.get("OPENCODE_SERVER_USERNAME", "").strip() or "opencode"
            token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    def _get_json(self, base_url: str, path: str, timeout: float = 4.0,
                  headers: Optional[dict[str, str]] = None) -> Any:
        request = urllib.request.Request(
            f"{base_url}{path}", headers=headers or self._headers(), method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            # OpenCode's 500 response usually includes a useful structured
            # error (for example a corrupt message row or a project mismatch).
            # Preserve a short, single-line version so the workspace log can
            # explain the failure instead of only reporting the status code.
            try:
                detail = exc.read(1200).decode("utf-8", errors="replace").strip()
            except Exception:
                detail = ""
            if detail:
                try:
                    parsed_detail = json.loads(detail)
                    if isinstance(parsed_detail, dict):
                        detail = str(
                            parsed_detail.get("message")
                            or parsed_detail.get("error")
                            or parsed_detail.get("_tag")
                            or detail
                        )
                except ValueError:
                    pass
                detail = " ".join(detail.split())[:500]
            if exc.code in (401, 403):
                raise _OpenCodeTransportError(
                    "OpenCode rejected the request (HTTP 401/403). The shared "
                    "password in ~/.config/opencode/service.json may be stale.",
                    status=exc.code, transient=False,
                ) from exc
            raise _OpenCodeTransportError(
                f"OpenCode returned HTTP {exc.code} for {path}"
                f"{': ' + detail if detail else '.'}",
                status=exc.code, transient=exc.code >= 500,
            ) from exc
        except Exception as exc:
            # Timeouts, refused connections, and resets: the server may have
            # restarted, so the caller is allowed to re-resolve its port.
            raise _OpenCodeTransportError(
                f"Could not reach OpenCode at {base_url}: {exc}", status=0,
            ) from exc
        try:
            return json.loads(payload)
        except ValueError as exc:
            raise RuntimeError(f"OpenCode returned a non-JSON response for {path}.") from exc

    def _fetch_json(self, path: str, timeout: float = 4.0, attempts: int = 3) -> Any:
        """GET ``path``, retrying transient failures with a short backoff.

        OpenCode occasionally answers 500 while a session is being written, and
        a restarted service can briefly refuse connections. Those are retried
        in place. A 4xx (bad id, stale password) is permanent and raised at
        once. The resolved port is only discarded for connection-level
        failures, since a 5xx still means the server is up.
        """
        last: Optional[Exception] = None
        for attempt in range(max(1, attempts)):
            base_url = self._ensure_server()
            try:
                return self._get_json(base_url, path, timeout=timeout)
            except _OpenCodeTransportError as exc:
                last = exc
                if exc.status == 0:
                    self._invalidate()  # the port may have changed
                if not exc.transient:
                    raise
            if attempt + 1 < attempts:
                time.sleep(min(0.4 * (2 ** attempt), 2.0))
        raise RuntimeError(f"OpenCode did not answer {path} ({last}).") from last

    def _cli_json(self, path: str) -> Any:
        """Fallback: let the CLI talk to its own service (it handles auth)."""
        executable = self._opencode_bin()
        if executable is None:
            return None
        try:
            result = subprocess.run(
                [executable, "api", "GET", path],
                capture_output=True, text=True, timeout=20, check=False,
            )
        except Exception:
            return None
        if result.returncode != 0:
            return None
        text = (result.stdout or "").strip()
        if not text or text.startswith("<"):
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None

    # -- shaping -----------------------------------------------------------
    @staticmethod
    def _timestamp(project: dict[str, Any]) -> float:
        value = project.get("time")
        if isinstance(value, dict):
            value = value.get("active") or value.get("updated") or value.get("created")
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @classmethod
    def _normalise_projects(cls, raw: Any) -> list[dict[str, Any]]:
        if isinstance(raw, dict):
            items = raw.get("projects") or raw.get("data") or []
        elif isinstance(raw, list):
            items = raw
        else:
            items = []

        # "Current" = the project OpenCode touched most recently.
        active_id = ""
        newest = -1.0
        for item in items:
            if not isinstance(item, dict):
                continue
            stamp = cls._timestamp(item)
            if stamp > newest:
                newest = stamp
                active_id = str(item.get("id") or "")

        # OpenCode can list the same folder more than once: a git project and a
        # directory project share a canonical path but have different ids. The
        # browser is folder-oriented, so fold those into one row and keep every
        # id in ``ids`` so no session is lost when it loads that folder.
        rows: list[dict[str, Any]] = []
        index: dict[str, dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            path = str(
                item.get("canonical") or item.get("worktree")
                or item.get("path") or item.get("directory") or ""
            )
            project_id = str(item.get("id") or "")
            name = str(item.get("name") or "").strip() or (Path(path).name if path else "")
            vcs = item.get("vcs")
            if isinstance(vcs, dict):
                vcs = vcs.get("type") or vcs.get("name")
            key = os.path.realpath(path) if path else ""
            row = index.get(key)
            if row is None:
                row = {
                    "id": "", "ids": [], "name": "OpenCode project", "path": path,
                    "vcs": "", "active": 0.0, "current": False,
                }
                index[key] = row
                rows.append(row)
            if project_id and project_id not in row["ids"]:
                row["ids"].append(project_id)
            if not row["id"]:
                row["id"] = project_id
            if row["name"] == "OpenCode project" and name:
                row["name"] = name
            if not row["vcs"] and isinstance(vcs, str) and vcs:
                row["vcs"] = vcs
            row["active"] = max(row["active"], cls._timestamp(item))
            if bool(active_id) and project_id == active_id:
                row["current"] = True

        rows.sort(key=lambda row: (
            not row["current"], -row["active"], row["name"].casefold(), row["path"].casefold(),
        ))
        for row in rows:
            # Keep the OpenCode activity timestamp so project browsers can
            # display when each folder was last used. The value is Unix ms,
            # matching OpenCode's project time fields.
            row["last_active"] = row.pop("active", 0.0)
        return rows

    # -- shaping: sessions + transcripts ----------------------------------
    @staticmethod
    def _age(ms: float) -> str:
        """Compact relative age ("now", "5m", "3h", "2d", else a date)."""
        if not ms:
            return ""
        seconds = max(0.0, time.time() - (ms / 1000.0))
        if seconds < 60:
            return "now"
        if seconds < 3600:
            return f"{int(seconds // 60)}m"
        if seconds < 86400:
            return f"{int(seconds // 3600)}h"
        if seconds < 604800:
            return f"{int(seconds // 86400)}d"
        return time.strftime("%b %d", time.localtime(ms / 1000.0))

    @classmethod
    def _normalise_sessions(cls, raw: Any, project_id: str) -> list[dict[str, Any]]:
        if isinstance(raw, dict):
            items = raw.get("data") or raw.get("sessions") or []
        elif isinstance(raw, list):
            items = raw
        else:
            items = []

        # ``project_id`` may hold one id or a comma-joined list of ids, because
        # one folder can map to several OpenCode projects (see
        # ``_normalise_projects``); a session belongs to the folder if it
        # matches any of them.
        wanted = {p for p in (str(project_id or "").split(",")) if p}
        rows: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("projectID") or item.get("project_id") or "")
            if wanted and pid not in wanted:
                continue
            # A subagent runs in a child session (it carries a ``parentID``);
            # it is not a conversation the reader can continue, so it is never
            # listed. Showing it invited opening it, which linked the child and
            # moved the conversation's OpenCode session pointer onto a
            # read-only run (incident 001).
            parent = str(item.get("parentID") or item.get("parent_id")
                         or item.get("parentId") or "").strip()
            if parent:
                continue
            title = str(item.get("title") or "").strip() or "Untitled session"
            model = item.get("model")
            model_id = model.get("id") if isinstance(model, dict) else ""
            agent = str(item.get("agent") or "")
            outcome = str(item.get("outcome") or "").strip()
            bits = [b for b in (agent, model_id) if b]
            subtitle = " · ".join(bits)
            if outcome:
                subtitle = f"{subtitle} · {outcome}" if subtitle else outcome
            stamp = item.get("time")
            updated = 0.0
            if isinstance(stamp, dict):
                try:
                    updated = float(stamp.get("updated") or stamp.get("created") or 0.0)
                except (TypeError, ValueError):
                    updated = 0.0
            rows.append({
                "id": str(item.get("id") or ""),
                "directory": str(item.get("directory") or ""),
                "title": title,
                "subtitle": subtitle,
                "outcome": outcome,
                "updated": updated,
                "age": cls._age(updated),
            })

        rows.sort(key=lambda row: row["updated"], reverse=True)
        return rows

    @classmethod
    def _tool_item(cls, part: dict[str, Any]) -> dict[str, Any]:
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        status = str(state.get("status") or "").lower()
        result = ""
        content = state.get("content")
        if isinstance(content, list):
            chunks = [
                str(c.get("text"))
                for c in content
                if isinstance(c, dict) and isinstance(c.get("text"), str)
            ]
            result = "\n".join(chunks)
        elif isinstance(state.get("output"), str):
            result = state["output"]
        error = status in {"error", "failed", "aborted"} or bool(state.get("error"))
        if state.get("error"):
            result = _oc_error_text(state.get("error"))
        return {
            "kind": "tool",
            "id": str(part.get("id") or ""),
            "name": str(part.get("name") or "tool"),
            "args": state.get("input") if isinstance(state.get("input"), dict) else {},
            "result": result,
            "error": error,
            "status": status or "unknown",
        }

    @staticmethod
    def _page_starts(messages: list[Any], size: int) -> list[int]:
        """Ascending start indices for message pages (``[0, ..., total]``).

        Walking back from the newest message in ``size`` chunks, each page is
        nudged forward to begin at a user message when one falls within a short
        window. A single very long assistant run, which has no user boundary to
        align to, is still chunked so it can load progressively.
        """
        total = len(messages)
        if total <= 0:
            return [0]
        starts = [total]
        end = total
        while end > 0:
            start = max(0, end - size)
            if start > 0:
                limit = min(end, start + max(4, size // 4))
                j = start
                while j < limit and str(messages[j].get("type") or "").lower() != "user":
                    j += 1
                if j < limit:
                    start = j
            starts.append(start)
            end = start
        starts.reverse()
        return starts

    @staticmethod
    def _user_files(msg: dict[str, Any]) -> list[dict[str, Any]]:
        """Chip metadata for a user message's file parts (bytes stay server-side)."""
        out: list[dict[str, Any]] = []
        for index, f in enumerate(msg.get("files") or []):
            if not isinstance(f, dict):
                continue
            name = str(f.get("name") or f.get("filename") or "")
            source = f.get("source") if isinstance(f.get("source"), dict) else {}
            uri = str(source.get("uri") or f.get("url") or "")
            path = ""
            if uri.startswith("file://"):
                path = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
            elif name.startswith("/"):
                path = name
            data = f.get("data")
            size = (len(data) * 3) // 4 if isinstance(data, str) else 0
            out.append({"name": Path(name or path or uri).name or f"file {index + 1}",
                        "mime": str(f.get("mime") or ""), "size": size,
                        "path": path, "index": index,
                        "inline": isinstance(data, str) and bool(data)})
        return out

    def attachment(self, session_id: str, message_id: str, index: int) -> dict[str, Any]:
        """One file part of a user message, as a data URL for previews."""
        session_id, message_id = str(session_id or ""), str(message_id or "")
        msg = None
        entry = self._transcript_cache.get(session_id)
        for row in reversed((entry or {}).get("messages") or []):
            if isinstance(row, dict) and row.get("id") == message_id:
                msg = row
                break
        if msg is None:
            path = (f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
                    f"/message/{urllib.parse.quote(message_id, safe='')}")
            raw = self._fetch_json(path, timeout=15.0, attempts=1)
            msg = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
        files = msg.get("files") if isinstance(msg, dict) else None
        if not isinstance(files, list) or not 0 <= int(index) < len(files):
            raise RuntimeError("That attachment is not in the session any more.")
        f = files[int(index)]
        mime = str(f.get("mime") or "application/octet-stream")
        data = f.get("data")
        if isinstance(data, str) and data:
            return {"mime": mime, "url": f"data:{mime};base64,{data}"}
        uri = str((f.get("source") or {}).get("uri") or "")
        if uri.startswith("file://"):
            from freeda_app.runtime import attachments

            return attachments.preview(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
        raise RuntimeError("OpenCode kept no copy of this attachment.")

    @classmethod
    def _transcript_items(cls, messages: list[Any]) -> list[dict[str, Any]]:
        """Fold OpenCode message records into the workspace's transcript items."""
        items: list[dict[str, Any]] = []
        turn_started_at = 0.0
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "").lower()
            if mtype == "user":
                text = msg.get("text")
                if not isinstance(text, str) or not text.strip():
                    meta = msg.get("metadata")
                    text = meta.get("displayText") if isinstance(meta, dict) else ""
                files = cls._user_files(msg)
                if (isinstance(text, str) and text.strip()) or files:
                    item = {"kind": "user", "text": text if isinstance(text, str) else ""}
                    if isinstance(msg.get("prompt_details"), dict):
                        item["prompt_details"] = msg["prompt_details"]
                    elif isinstance(text, str):
                        recovered = cls._recover_opencode_prompt_details(text)
                        if recovered:
                            item["prompt_details"] = recovered
                    if files:
                        item.update(id=str(msg.get("id") or ""), files=files)
                    items.append(item)
                    turn_started_at = cls._created(msg)
            elif mtype == "assistant":
                message_id = str(msg.get("id") or "")
                text_ord = 0
                reason_ord = 0
                final_text_item: Optional[dict[str, Any]] = None
                for part in msg.get("content") or []:
                    if not isinstance(part, dict):
                        continue
                    ptype = str(part.get("type") or "").lower()
                    if ptype == "reasoning":
                        text = part.get("text")
                        if isinstance(text, str) and text.strip():
                            items.append({"kind": "reasoning", "text": text,
                                          "key": f"reason:{message_id}:{reason_ord}"})
                        reason_ord += 1
                    elif ptype == "text":
                        text = part.get("text")
                        if isinstance(text, str) and text.strip():
                            final_text_item = {"kind": "assistant", "text": text,
                                               "key": f"text:{message_id}:{text_ord}"}
                            items.append(final_text_item)
                        text_ord += 1
                    elif ptype == "tool":
                        items.append(cls._tool_item(part))
                    elif ptype:
                        items.append({"kind": "event", "label": ptype,
                                      "payload": part})
                if final_text_item is not None:
                    stamp = msg.get("time") if isinstance(msg.get("time"), dict) else {}
                    created_ms = int(stamp.get("created") or 0)
                    completed_ms = int(stamp.get("completed") or created_ms)
                    elapsed = max(0.0, (completed_ms - created_ms) / 1000.0)
                    token_usage = msg.get("tokens") if isinstance(msg.get("tokens"), dict) else {}
                    output_tokens = int(token_usage.get("output") or 0)
                    if not output_tokens:
                        try:
                            from freeda_app.runtime import context_utils
                            output_tokens = context_utils.estimate_tokens(final_text_item["text"])
                        except Exception:
                            output_tokens = 0
                    try:
                        from freeda_app.runtime import context_utils
                        tps = context_utils.tokens_per_second(output_tokens, elapsed)
                    except Exception:
                        tps = 0.0
                    final_text_item["turn_meta"] = {
                        "model": _oc_model_label(msg.get("model")),
                        "tps": tps,
                        "tps_estimated": not bool(token_usage.get("output")),
                        "response_at": completed_ms / 1000.0 if completed_ms else cls._created(msg),
                    }
                label = cls._assistant_status(msg)
                if label:
                    # The backend/model/token line, not a step status: it renders
                    # as the attribution chip below the turn, so the fold keeps
                    # reading `Completed`/`Failed` rather than this line.
                    items.append({"kind": "status", "label": label, "attribution": True})
                if msg.get("error"):
                    cls._push_unique(items, _oc_error_item(msg["error"], msg.get("retry")))
            elif mtype == "compaction":
                if str(msg.get("status") or "completed") == "failed":
                    cls._push_unique(items, _oc_error_item(msg.get("error") or "Context compaction failed"))
                else:
                    items.append(_oc_compaction_item(msg))
            elif mtype == "idle":
                outcome = str(msg.get("outcome") or "").strip()
                if outcome == "failed":
                    cls._push_unique(items, _oc_error_item(msg.get("error") or "The run failed"))
                elif outcome == "interrupted":
                    cls._push_unique(items, _oc_error_item({"type": "aborted"}))
                elif outcome and outcome.lower() not in {"success", "succeeded", "completed"}:
                    items.append({"kind": "status", "label": outcome})
            elif mtype == "model-switched":
                label = _oc_model_label(msg.get("model"))
                prev = _oc_model_label(msg.get("previous"))
                if label and label != prev:
                    items.append({"kind": "notice", "tone": "info", "icon": "cpu",
                                  "label": f"Model → {label}",
                                  "detail": f"was {prev}" if prev else ""})
            elif mtype == "agent-switched":
                agent = str(msg.get("agent") or "")
                if agent and agent != str(msg.get("previous") or ""):
                    items.append({"kind": "notice", "tone": "info", "icon": "bot",
                                  "label": f"Agent → {agent}", "detail": ""})
            elif mtype == "synthetic":
                notice = _oc_synthetic_notice(msg.get("text"))
                if notice:
                    items.append(notice)
            elif mtype == "woven":
                woven = cls._woven_items(msg)
                if msg.get("role") == "user":
                    turn_started_at = cls._created(msg)
                else:
                    response_at = cls._created(msg)
                    replies = [item for item in woven if item.get("kind") == "assistant"]
                    if replies:
                        reply = replies[-1]
                        try:
                            from freeda_app.runtime import context_utils
                            out_tokens = context_utils.estimate_tokens(reply.get("text") or "")
                            tps = context_utils.tokens_per_second(
                                out_tokens, response_at - turn_started_at)
                        except Exception:
                            tps = 0.0
                        reply["turn_meta"] = {
                            "model": str(msg.get("model") or ""), "tps": tps,
                            "tps_estimated": tps > 0,
                            "response_at": response_at,
                        }
                items.extend(woven)
            elif mtype:
                items.append({"kind": "event", "label": mtype, "payload": msg})
        return items

    @staticmethod
    def _recover_opencode_prompt_details(text: str) -> dict[str, str]:
        """Recover legacy details only when the saved native prompt has our markers."""
        current = "CURRENT USER REQUEST — THIS IS THE TASK FOR THIS TURN."
        background = "HISTORICAL CONTEXT — BACKGROUND ONLY."
        if current not in text or background not in text:
            return {}
        before_current, _, _request = text.partition(current)
        system, _, injected = before_current.partition(background)
        if not system.strip():
            return {}
        return {
            "system_prompt": system.strip(),
            "system_label": "Recovered from the saved OpenCode prompt",
            "system_note": "Recovered from this turn's stored OpenCode request.",
            "injected_prompt": injected.strip(),
        }

    @classmethod
    def _woven_items(cls, msg: dict[str, Any]) -> list[dict[str, Any]]:
        """Render a canonical code turn, retaining its reasoning and tools."""
        text = str(msg.get("text") or "")
        if msg.get("role") == "user":
            return [{"kind": "user", "text": text,
                     "prompt_details": msg.get("prompt_details") or {}}] if text.strip() else []
        name = cls._BACKEND_NAMES.get(str(msg.get("backend") or ""),
                                      str(msg.get("backend") or "another agent").title())
        blocks = msg.get("blocks") if isinstance(msg.get("blocks"), list) else []
        tool_blocks = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool"]
        tools = tool_blocks or msg.get("tools") or []
        bits = [name, str(msg.get("model") or "")]
        if tools:
            bits.append(f"{len(tools)} tool{'s' if len(tools) != 1 else ''}")
        items: list[dict[str, Any]] = []
        if blocks:
            text_ord = reason_ord = 0
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                kind = str(block.get("type") or "")
                if kind == "text" and str(block.get("text") or "").strip():
                    items.append({"kind": "assistant", "text": str(block["text"]),
                                  "key": f"text:{msg.get('id')}:{text_ord}"})
                    text_ord += 1
                elif kind == "reasoning" and str(block.get("text") or "").strip():
                    items.append({"kind": "reasoning", "text": str(block["text"]),
                                  "key": f"reason:{msg.get('id')}:{reason_ord}"})
                    reason_ord += 1
                elif kind == "narration" and str(block.get("text") or "").strip():
                    items.append({"kind": "narration", "text": str(block["text"]),
                                  "label": "Narration"})
                elif kind == "tool":
                    items.append({"kind": "tool", "id": str(block.get("id") or ""),
                                  "name": str(block.get("name") or "tool"),
                                  "args": block.get("args") or {},
                                  "result": block.get("result") or "",
                                  "error": bool(block.get("error")),
                                  "status": str(block.get("status") or "unknown")})
                elif kind == "compaction":
                    items.append({"kind": "compaction",
                                  "summary": str(block.get("summary") or ""),
                                  "meta": str(block.get("meta") or "")})
                elif kind == "event":
                    label = str(block.get("label") or "Event")
                    if not label.startswith(("Model ·", "Model →")):
                        detail = str(block.get("detail") or "")
                        if str(block.get("tone") or "") == "error":
                            items.append({"kind": "error", "label": label,
                                          "message": detail or label})
                        else:
                            item = {"kind": "event", "label": label,
                                    "detail": detail,
                                    "icon": str(block.get("icon") or "activity"),
                                    "tone": str(block.get("tone") or "info")}
                            if isinstance(block.get("payload"), dict):
                                item["payload"] = block["payload"]
                            items.append(item)
        else:
            reasoning = str(msg.get("reasoning") or "")
            if reasoning.strip():
                items.append({"kind": "reasoning", "text": reasoning,
                              "key": f"reason:{msg.get('id')}:0"})
            if text.strip():
                items.append({"kind": "assistant", "text": text,
                              "key": f"text:{msg.get('id')}:0"})
        # `name · model · N tools` is the attribution line, not a step status;
        # flagged so the fold still reads `Completed` for a history turn.
        items.append({"kind": "status", "label": " · ".join(b for b in bits if b),
                      "attribution": True})
        return items

    @staticmethod
    def _push_unique(items: list[dict[str, Any]], item: dict[str, Any]) -> None:
        """Append ``item`` unless it repeats the error/notice just before it.

        OpenCode records a failure on the assistant step *and* on the idle
        marker that ends the run; showing both would double every error.
        """
        for prev in reversed(items[-3:]):
            if prev.get("kind") not in ("error", "notice", "status"):
                break
            if prev.get("kind") == item.get("kind") and (
                (item["kind"] == "error" and prev.get("message") == item.get("message"))
                or (item["kind"] == "notice" and prev.get("label") == item.get("label"))
            ):
                return
        items.append(item)

    @staticmethod
    def _model_summary(info: Any, messages: list[Any]) -> dict[str, Any]:
        """The session's selected model (used for the next turn) and the model
        the most recent step actually ran on."""
        info = info if isinstance(info, dict) else {}
        last: dict[str, str] = {}
        selected = _oc_model(info.get("model"))
        for msg in reversed(messages):
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "")
            if not last and mtype == "assistant":
                last = _oc_model(msg.get("model"))
            if not selected and mtype == "model-switched":
                selected = _oc_model(msg.get("model"))
            if not selected and mtype == "user" and isinstance(msg.get("metadata"), dict):
                selected = _oc_model(msg["metadata"].get("model"))
            if last and selected:
                break
        return {"selected": selected or last, "last": last,
                "agent": str(info.get("agent") or "")}

    @staticmethod
    def _assistant_status(msg: dict[str, Any]) -> str:
        model = msg.get("model")
        model_id = model.get("id") if isinstance(model, dict) else ""
        finish = str(msg.get("finish") or "").strip()
        if finish.lower() in {"success", "succeeded", "completed"}:
            finish = ""
        tokens = msg.get("tokens") if isinstance(msg.get("tokens"), dict) else {}
        bits = [b for b in ("OpenCode", model_id, finish) if b]
        try:
            out = int(tokens.get("output") or 0)
            if out:
                bits.append(f"{out} tok")
        except (TypeError, ValueError):
            pass
        return " · ".join(bits)

    # -- public ------------------------------------------------------------
    def list_projects(self) -> dict[str, Any]:
        last_error: Optional[Exception] = None
        raw: Any = None
        try:
            raw = self._fetch_json(self._PROJECTS_PATH)
        except Exception as exc:
            last_error = exc
        if raw is not None:
            return {
                "ok": True,
                "projects": self._normalise_projects(raw),
                "server": self._ensure_server(),
            }

        # HTTP failed; when a URL was explicitly configured we respect it and
        # report the failure rather than silently using a different server.
        if not self._configured_url:
            raw = self._cli_json(self._PROJECTS_PATH)
            if raw is not None:
                return {
                    "ok": True,
                    "projects": self._normalise_projects(raw),
                    "server": self._configured_url or "",
                }
        raise RuntimeError(
            f"OpenCode did not return a project list ({last_error}). "
            "Check that `opencode service status` reports a running server."
        )

    def list_sessions(self, project_id: str = "") -> dict[str, Any]:
        last_error: Optional[Exception] = None
        rows: Optional[list[dict[str, Any]]] = None
        try:
            rows = self._all_sessions()
        except Exception as exc:
            last_error = exc
        if rows is not None:
            return {
                "ok": True,
                "sessions": self._normalise_sessions({"data": rows}, project_id),
                "server": self._ensure_server(),
            }

        if not self._configured_url:
            raw = self._cli_json(f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}")
            if raw is not None:
                return {
                    "ok": True,
                    "sessions": self._normalise_sessions(raw, project_id),
                    "server": self._configured_url or "",
                }
        raise RuntimeError(
            f"OpenCode did not return a session list ({last_error}). "
            "Check that `opencode service status` reports a running server."
        )

    def _all_sessions(self) -> list[dict[str, Any]]:
        """Every session the server knows, newest first.

        OpenCode pages ``/api/session``: a fixed-size list plus
        ``cursor.next``. Reading only the first page hides older projects
        entirely, which the workspace then shows as "No sessions in this
        project yet." Follow the cursor until it runs out, de-duplicating by
        id because a row can move between pages while sessions are written.
        """
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        path = f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}"
        for page in range(self._SESSIONS_MAX_PAGES):
            try:
                raw = self._fetch_json(path, timeout=8.0)
            except Exception:
                if page == 0:
                    raise  # first page failed: let the caller fall back
                break  # keep the pages already read rather than lose them all
            items, cursor = self._session_page(raw)
            added = 0
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("id") or "")
                if key and key in seen:
                    continue
                seen.add(key)
                rows.append(item)
                added += 1
            if not cursor or not added:
                break
            path = (f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}"
                    f"&cursor={urllib.parse.quote(cursor, safe='')}")
        return rows

    @staticmethod
    def _session_page(raw: Any) -> tuple[list[Any], str]:
        """Split one ``/api/session`` response into rows and its next cursor."""
        cursor: Any = None
        if isinstance(raw, dict):
            items = raw.get("data") or raw.get("sessions") or []
            cursor = raw.get("cursor")
        elif isinstance(raw, list):
            items = raw
        else:
            items = []
        if not isinstance(items, list):
            items = []
        if isinstance(cursor, dict):
            cursor = cursor.get("next")
        return items, str(cursor or "")

    def delete_session(self, session_id: str) -> bool:
        """Permanently delete an OpenCode session and its child sessions."""
        session_id = str(session_id or "").strip()
        if not session_id:
            raise ValueError("A session id is required.")
        path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
        request = urllib.request.Request(
            f"{self._ensure_server()}{path}",
            headers=self._headers(),
            method="DELETE",
        )
        try:
            # Do not retry a destructive request after a lost connection: the
            # server may already have completed the deletion.
            with urllib.request.urlopen(request, timeout=15.0) as response:
                if response.status not in (200, 202, 204):
                    raise RuntimeError(
                        f"OpenCode returned HTTP {response.status} deleting session."
                    )
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read(800).decode("utf-8", errors="replace").strip()
            except Exception:
                detail = ""
            if detail:
                try:
                    data = json.loads(detail)
                    if isinstance(data, dict):
                        detail = str(data.get("message") or data.get("error") or detail)
                except ValueError:
                    pass
                detail = " ".join(detail.split())[:300]
            raise RuntimeError(
                f"OpenCode returned HTTP {exc.code} deleting session"
                f"{': ' + detail if detail else '.'}"
            ) from exc
        except Exception as exc:
            raise RuntimeError(f"Could not delete OpenCode session: {exc}") from exc

        with self._session_lock(session_id):
            self._transcript_cache.pop(session_id, None)
        return True

    def _session_lock(self, session_id: str) -> "threading.RLock":
        """One lock per session, so a slow history fetch never blocks other sessions."""
        with self._transcript_lock:
            return self._transcript_locks.setdefault(session_id, threading.RLock())

    _FETCH_PAGE = 100  # messages per OpenCode request; usually covers eight turns

    def _fetch_older(self, session_id: str, entry: dict[str, Any]) -> None:
        """Pull one more (older) page from OpenCode into ``entry['messages']``.

        Pages run newest-first and are prepended, so the list stays oldest-first
        and indices measured from its end never shift. A page the server cannot
        serialize (HTTP 500) is retried with a smaller limit to isolate the bad
        record; if it still fails, older history is marked unreachable.
        """
        path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}/message"
        while True:
            query: dict[str, str] = {"limit": str(entry["limit"])}
            if entry["cursor"]:
                # OpenCode rejects ``order`` once a cursor is supplied.
                query["cursor"] = entry["cursor"]
            else:
                query["order"] = "desc"
            try:
                page = self._fetch_json(
                    f"{path}?{urllib.parse.urlencode(query)}", timeout=15.0, attempts=3,
                )
            except Exception as exc:
                if entry["limit"] > 5:
                    entry["limit"] = 5
                    continue
                if entry["limit"] > 1:
                    entry["limit"] = 1
                    continue
                # Transient or poisoned page: stay retryable (scroll up / click
                # the banner) instead of ending history for good.
                entry["error"] = exc
                return
            entry["error"] = None
            entry["limit"] = min(self._FETCH_PAGE, entry["limit"] * 5)
            if isinstance(page, dict):
                rows = page.get("data") or []
                cur = page.get("cursor")
                nxt = cur.get("next") if isinstance(cur, dict) else None
            else:
                rows = page if isinstance(page, list) else []
                nxt = None
            if isinstance(rows, list):
                entry["messages"][:0] = list(reversed(rows))
            nxt = str(nxt or "")
            if not nxt or nxt == entry["cursor"] or not rows:
                entry["done"] = True
            entry["cursor"] = nxt
            return

    def _background_service(self) -> Optional[tuple[str, dict[str, str]]]:
        """The OpenCode background service, when Freeda is pinned to another server.

        ``FREEDA_OPENCODE_SERVER_URL`` can point at an older ``opencode serve``
        that shares the database with a newer OpenCode (the desktop app). The
        older server then fails to decode records the newer one wrote, so
        transcript reads fall back to the background service, which uses its
        own password from ``service.json`` rather than Freeda's.
        """
        if not self._configured_url:
            return None
        if self._background is None:
            url = ""
            executable = self._opencode_bin()
            if executable:
                url = self._status_url(executable) or ""
            if url.rstrip("/") == self._configured_url:
                url = ""
            headers = {"Accept": "application/json"}
            try:
                data = json.loads((Path.home() / ".config" / "opencode" / "service.json")
                                  .read_text(encoding="utf-8"))
                password = str(data.get("password") or "") if isinstance(data, dict) else ""
            except Exception:
                password = ""
            if password:
                token = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
                headers["Authorization"] = f"Basic {token}"
            self._background = (url, headers)
        url, headers = self._background
        return (url, headers) if url else None

    def _load_export(self, session_id: str, entry: dict[str, Any]) -> bool:
        path = (f"/api/experimental/session/"
                f"{urllib.parse.quote(session_id, safe='')}/export")
        try:
            raw = self._fetch_json(path, timeout=30.0, attempts=1)
        except Exception:
            raw = None
            fallback = self._background_service()
            if fallback is not None:
                try:
                    raw = self._get_json(fallback[0], path, timeout=30.0, headers=fallback[1])
                except Exception:
                    raw = None
        data = raw.get("data") if isinstance(raw, dict) else None
        rows = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not rows:
            return False
        entry.update(messages=[m for m in rows if isinstance(m, dict)],
                     done=True, error=None, info=data.get("info"))
        return True

    def _session_info(self, session_id: str, entry: dict[str, Any]) -> Any:
        """Session metadata (selected model, agent); comes free with the export."""
        if isinstance(entry.get("info"), dict):
            return entry["info"]
        path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
        try:
            raw = self._fetch_json(path, timeout=5.0, attempts=1)
        except Exception:
            return None
        info = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
        entry["info"] = info if isinstance(info, dict) else None
        return entry["info"]

    def _transcript_entry(self, session_id: str, refresh: bool) -> dict[str, Any]:
        """Per-session paging state. ``refresh`` restarts it from the newest page."""
        with self._session_lock(session_id):
            entry = self._transcript_cache.get(session_id)
            if entry and not refresh:
                return entry
            entry = {"messages": [], "cursor": "", "done": False,
                     "limit": self._FETCH_PAGE, "error": None}
            self._transcript_cache[session_id] = entry
            # Start with the newest page. Export reads the entire session in a
            # single response and makes opening a large session wait on history
            # the user has not asked to see yet; older pages load on demand.
            self._fetch_older(session_id, entry)
            if not entry["messages"] and entry["error"] is not None:
                # Keep export as a recovery path for servers that cannot page
                # this session, rather than the normal open path.
                if self._load_export(session_id, entry):
                    self._weave(session_id, entry)
                    return entry
                entry["done"] = True
                self._transcript_cache.pop(session_id, None)
                raw = None
                if not self._configured_url:
                    path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}/message"
                    raw = self._cli_json(f"{path}?limit=1000&order=desc")
                rows = raw.get("data") if isinstance(raw, dict) else raw
                if not isinstance(rows, list) or not rows:
                    raise RuntimeError(
                        f"OpenCode did not return the session transcript ({entry['error']})."
                    ) from entry["error"]
                entry.update(messages=list(reversed(rows)), done=True, error=None)
                self._weave(session_id, entry)
                self._transcript_cache[session_id] = entry
            return entry

    _BACKEND_NAMES = {"opencode": "OpenCode", "copilot": "Copilot", "codex": "Codex"}

    @staticmethod
    def _created(msg: Any) -> float:
        stamp = msg.get("time") if isinstance(msg, dict) else None
        try:
            return float((stamp or {}).get("created") or 0) / 1000.0
        except (TypeError, ValueError, AttributeError):
            return 0.0

    @classmethod
    def woven_messages(cls, conv: str, *, include_opencode: bool = False,
                       rows_override: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
        """Conversation turns from the shared log as transcript records."""
        from freeda_app.runtime import code_backend

        out = []
        rows = list(enumerate(rows_override if rows_override is not None
                              else code_backend.read_turns(conv)))
        rows.sort(key=lambda pair: (float(pair[1].get("ts") or 0), pair[0]))
        for i, row in rows:
            if not include_opencode and row.get("backend") == "opencode":
                continue
            role = str(row.get("role") or "")
            common = {"id": f"woven:{conv}:{i}",
                      "time": {"created": int(float(row.get("ts") or 0) * 1000)}}
            if role == "compaction":
                out.append({**common, "type": "compaction", "status": "completed",
                            "summary": str(row.get("content") or ""),
                            "reason": "OpenCode compacted context",
                            "model": {"id": str(row.get("model") or "")}})
            elif role == "compaction_error":
                out.append({**common, "type": "compaction", "status": "failed",
                            "error": str(row.get("content") or "Context compaction failed")})
            else:
                out.append({**common, "type": "woven", "role": role,
                            "backend": str(row.get("backend") or "freeda"),
                            "text": str(row.get("content") or ""),
                            "tools": list(row.get("tools") or []),
                            "blocks": list(row.get("blocks") or []),
                            "reasoning": str(row.get("reasoning") or ""),
                            "model": str(row.get("model") or ""),
                            "prompt_details": row.get("prompt_details") or {}})
        return out

    def _weave(self, session_id: str, entry: dict[str, Any]) -> None:
        """Interleave turns other agents (Copilot) ran in this session's
        Freeda conversation, so one transcript shows the whole conversation."""
        try:
            from freeda_app.runtime import code_backend

            conv = code_backend.conversation_for("opencode", session_id)
            woven = self.woven_messages(conv) if conv else []
            all_rows = self.woven_messages(conv, include_opencode=True) if conv else []
        except Exception as exc:
            print(f"[workspace] weave {session_id}: {exc}", flush=True)
            return
        if not woven:
            woven = []
        # OpenCode's native transcript is shown instead of a duplicate woven
        # user row. Copy saved prompt details onto that native row by exact
        # authored text so capture survives refresh and older-message paging.
        prompt_rows: dict[str, dict[str, Any]] = {}
        for row in all_rows:
            if row.get("type") == "woven" and row.get("role") == "user" and row.get("prompt_details"):
                prompt_rows[str(row.get("text") or "").strip()] = row["prompt_details"]
        merged: list[Any] = []
        native = [m for m in entry["messages"] if not (isinstance(m, dict) and m.get("type") == "woven")]
        for msg in native:
            if not isinstance(msg, dict) or str(msg.get("type") or "").lower() != "user":
                continue
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                meta = msg.get("metadata")
                text = meta.get("displayText") if isinstance(meta, dict) else ""
            detail = prompt_rows.get(str(text or "").strip())
            if detail:
                msg["prompt_details"] = detail
        j = 0
        last = 0.0
        for msg in native:
            stamp = self._created(msg) or last
            while j < len(woven) and self._created(woven[j]) <= stamp:
                merged.append(woven[j]); j += 1
            merged.append(msg)
            last = stamp
        merged.extend(woven[j:])
        entry["messages"] = merged

    @staticmethod
    def native_rows(messages: list[Any]) -> list[dict[str, Any]]:
        """User/assistant text of an OpenCode session, for the shared log.

        Consecutive assistant steps of one run are joined into one reply.
        """
        rows: list[dict[str, Any]] = []
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "")
            ts = _OpenCodeProjectService._created(msg)
            if mtype == "user":
                text = msg.get("text")
                if not isinstance(text, str) or not text.strip():
                    meta = msg.get("metadata")
                    text = meta.get("displayText") if isinstance(meta, dict) else ""
                if isinstance(text, str) and text.strip():
                    rows.append({"role": "user", "content": text.strip(), "ts": ts})
            elif mtype == "assistant":
                parts = [str(p.get("text") or "") for p in msg.get("content") or []
                         if isinstance(p, dict) and p.get("type") == "text"]
                text = "\n\n".join(t.strip() for t in parts if t.strip())
                if not text:
                    continue
                model = msg.get("model")
                model_id = str(model.get("id") or "") if isinstance(model, dict) else ""
                if rows and rows[-1]["role"] == "assistant":
                    rows[-1]["content"] += "\n\n" + text
                    rows[-1]["ts"] = ts or rows[-1]["ts"]
                else:
                    rows.append({"role": "assistant", "content": text, "ts": ts,
                                 "model": model_id})
        return rows

    def cached_messages(self, session_id: str) -> list[Any]:
        entry = self._transcript_cache.get(session_id) or {}
        return [m for m in entry.get("messages") or []
                if not (isinstance(m, dict) and m.get("type") == "woven")]

    def _ensure_turns(self, session_id: str, entry: dict[str, Any], shown: int,
                      turns: int) -> None:
        """Fetch pages until the visible window contains ``turns`` user turns."""
        with self._session_lock(session_id):
            while not entry["done"]:
                messages = entry["messages"]
                end = max(0, len(messages) - shown)
                user_turns = sum(
                    1 for msg in messages[:end]
                    if str(msg.get("type") or "").lower() == "user"
                )
                if user_turns >= turns:
                    break
                self._fetch_older(session_id, entry)
                if entry["error"] is not None:
                    break

    def _transcript_page(
        self, session_id: str, entry: dict[str, Any], shown: int,
    ) -> dict[str, Any]:
        """The page ending ``shown`` messages before the newest one.

        ``cursor`` is the count of newest messages displayed so far (distance
        from the end), which stays valid as older history is fetched lazily.
        """
        with self._session_lock(session_id):
            self._ensure_turns(session_id, entry, shown, self._TRANSCRIPT_TURNS)
            messages = entry["messages"]
            end = max(0, len(messages) - shown)
            starts = [i for i, msg in enumerate(messages[:end])
                      if str(msg.get("type") or "").lower() == "user"]
            start = starts[-self._TRANSCRIPT_TURNS] if len(starts) >= self._TRANSCRIPT_TURNS else 0
            window = messages[start:end]
            has_more = start > 0 or not entry["done"]
            return {
                "ok": True,
                "session": {"id": session_id},
                "items": self._transcript_items(window),
                "cursor": len(messages) - start,
                "has_more": has_more and (bool(window) or entry["error"] is not None),
                "loaded_messages": len(window),
                "unreachable": entry["error"] is not None and start == 0,
                "error_detail": str(entry["error"])[:300] if entry["error"] is not None else "",
            }

    def session_transcript(self, session_id: str) -> dict[str, Any]:
        """Newest page of a session's transcript, plus a cursor for older pages."""
        session_id = str(session_id or "").strip()
        if not session_id:
            raise RuntimeError("A session id is required.")
        entry = self._transcript_entry(session_id, refresh=True)
        page = self._transcript_page(session_id, entry, 0)
        info = self._session_info(session_id, entry)
        page["model"] = self._model_summary(info, entry["messages"])
        # A subagent runs in a child session, which carries a ``parentID``; the
        # caller must not open it as a project conversation (incident 001).
        page["parentID"] = (str((info or {}).get("parentID") or "")
                            if isinstance(info, dict) else "")
        try:
            page["server"] = self._ensure_server()
        except Exception:
            page["server"] = ""
        return page

    def transcript_page(self, session_id: str, cursor: int) -> dict[str, Any]:
        """The page of messages older than the ``cursor`` newest (for scroll-up)."""
        session_id = str(session_id or "").strip()
        if not session_id:
            raise RuntimeError("A session id is required.")
        try:
            shown = max(0, int(cursor))
        except (TypeError, ValueError):
            shown = 0
        entry = self._transcript_entry(session_id, refresh=False)
        return self._transcript_page(session_id, entry, shown)

    def stream_events(self, stop: threading.Event, on_event: Any,
                      on_state: Any = None) -> None:
        """Read ``/api/event`` (SSE) and pass each decoded event to ``on_event``.

        Runs until ``stop`` is set. A dropped connection re-resolves the
        server and reconnects with backoff, so a restarted service is picked
        up without the caller doing anything. ``on_state(up, detail)`` is
        told when the connection is lost and when it comes back.
        """
        down = False
        delay = 1.0
        while not stop.is_set():
            try:
                base_url = self._ensure_server()
                request = urllib.request.Request(
                    f"{base_url}{self._EVENTS_PATH}",
                    headers=self._headers(), method="GET",
                )
                # Heartbeats keep this connection warm; the timeout only fires
                # when the server has gone quiet for over a minute.
                with urllib.request.urlopen(request, timeout=70) as response:
                    if down and on_state is not None:
                        on_state(True, "")
                    down = False
                    delay = 1.0
                    for raw in response:
                        if stop.is_set():
                            return
                        line = raw.decode("utf-8", "replace").strip()
                        if not line or line.startswith(":") or not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if not payload:
                            continue
                        try:
                            event = json.loads(payload)
                        except ValueError:
                            continue
                        if isinstance(event, dict):
                            on_event(event)
                raise ConnectionError("OpenCode closed the event stream")
            except Exception as exc:
                if stop.is_set():
                    return
                if not down and on_state is not None:
                    on_state(False, f"{type(exc).__name__}: {exc}"[:200])
                down = True
                self._invalidate()
                stop.wait(delay)
                delay = min(delay * 2, 15.0)

    def close(self) -> None:
        self._invalidate()


CONV_PREFIX = "conv:"

# An in-place restart waits for the running turn before it re-execs, polling every
# ``_RESTART_POLL`` seconds; ``RESTART_MAX_WAIT`` caps the wait so a genuinely
# stuck turn cannot hold the restart forever (0 disables the cap). See
# ``WorkspaceApi.finish_live_turns_for_restart``.
_RESTART_POLL = 0.5
RESTART_MAX_WAIT = float(os.environ.get("FREEDA_WORKSPACE_RESTART_MAX_WAIT") or 1800)
# If the wait cap elapses with the turn still running, the restart asks this
# window's own turn to stop and gives its backend this long to tear down the
# process tree before the turn is closed (incident 009, docs/INCIDENTS.md).
_RESTART_CLEANUP_WAIT = float(
    os.environ.get("FREEDA_WORKSPACE_RESTART_CLEANUP_WAIT") or 10)


def weave_code_conversations(data: dict[str, Any], folder: str) -> None:
    """Expose one stable ``conv:`` row per Freeda conversation in this folder.

    OpenCode native session rows linked to a Freeda conversation are hidden;
    unlinked native sessions remain available as standalone legacy rows.

    Phase 3 (spec §10.2): one project session per code folder, so only the
    newest conversation in this folder is listed. Its older siblings are still
    hidden from the native list (they are Freeda sessions, not standalone).
    """
    from freeda_app.runtime import code_backend

    conversations = code_backend.conversations_in(folder)
    visible_conversations = {row["conversation"] for row in conversations}
    rows = [row for row in (data.get("sessions") or [])
            if code_backend.conversation_for("opencode", str(row.get("id") or ""))
            not in visible_conversations]
    extra = []
    for conv in conversations[:1]:
        turns = code_backend.read_turns(conv["conversation"])
        first = next((t["content"] for t in turns if t.get("role") == "user"), "")
        # A stored title (``code_backend.set_title``) is the owner's name for the
        # session; only fall back to the first prompt when none was set.
        title = (str(conv.get("title") or "").strip()
                 or " ".join(str(first).split())[:80] or "Code conversation")
        names = [_OpenCodeProjectService._BACKEND_NAMES.get(b, b) for b in conv["backends"]]
        labels = " · ".join(names or ["Freeda"])
        extra.append({
            "id": CONV_PREFIX + conv["conversation"],
            "directory": folder, "title": title,
            "subtitle": labels + f" · {sum(1 for t in turns if t.get('role') == 'assistant')} turns",
            "outcome": "", "kind": "conversation", "backends": conv["backends"],
            "updated": conv["updated"] * 1000.0,
            "age": _OpenCodeProjectService._age(conv["updated"] * 1000.0),
        })
    if extra:
        rows = sorted(rows + extra, key=lambda r: float(r.get("updated") or 0), reverse=True)
    data["sessions"] = rows


class WorkspaceApi:
    """pywebview bridge: JS -> Python for turns, modes, sessions and voice.

    Python -> JS goes through ``window.FreedaBridge.onEvent(...)``. The model
    client's own stream (route/reasoning/tool_start/tool_end/text/error) is
    forwarded by registering this object as an event sink on ``assistant``.
    """

    # The UI has one mode; Freeda has three independent toggles.
    _TOGGLES = {
        "chat": (0, 0, 0),
        "plan": (1, 0, 0),   # "Brain" in the UI
        "work": (0, 1, 0),
        "code": (0, 0, 1),
    }

    def __init__(self) -> None:
        self._window: Optional[webview.Window] = None
        self._sink = self._on_client_event
        self._registered = False
        self._lock = threading.Lock()
        self._active = False
        self._stop = False
        self._streamed = ""
        # The mode this window last applied, the project conversation the
        # composer is pointed at (set by ``_continue_code``), and the title of
        # the chat transcript most recently resumed. A mode change while either
        # session is live asks first via the approvals card, so a turn cannot be
        # written into it from another mode unnoticed.
        self._mode = ""
        self._open_conv = ""
        self._chat_title = ""
        self._tool_ids: dict[str, list[tuple[str, float]]] = {}
        self._tool_calls: dict[str, tuple[str, float]] = {}
        self._tool_seq = 0
        # Monotonic UI sequence so a late notice can be inserted where it
        # happened instead of being appended under the answer.
        self._emit_seq = 0
        self._emit_lock = threading.Lock()
        self._last_reason = 0.0
        self._opencode_projects = _OpenCodeProjectService()
        self._native_history_cache: dict[tuple[str, str], list[dict[str, Any]]] = {}
        # Turn ids whose recovery block already started a new turn, so a double
        # click cannot run the continuation twice.
        self._recovered: set[str] = set()
        # Approval requests arrive on the agent thread; the card is only usable
        # if this window is actually on screen, so a presenter callback raises it.
        self._approval_sink = self._on_approval_request
        self._approval_closer = self._on_approval_closed
        self._presenter: Optional[Any] = None
        # Live OpenCode transcript: one SSE reader + one delta flusher per
        # watched session. Buffers are coalesced so a fast model does not
        # hammer the JS bridge once per token.
        self._live_lock = threading.RLock()
        self._live_session = ""
        self._live_stop: Optional[threading.Event] = None
        self._live_text: dict[str, str] = {}
        self._live_reason: dict[str, str] = {}
        self._live_closed: set[str] = set()
        self._live_models: dict[str, str] = {}
        self._live_compact = ""
        self._live_last_error = ""
        self._live_flush = threading.Event()
        # The live_turn journal this watcher is publishing (Phase 2): a native
        # OpenCode session a workspace turn is not driving still reaches the
        # phone. ``_live_turn_tools`` maps a tool id to its name so tool_start
        # and tool_end pair up.
        self._live_turn_id = ""
        self._live_turn_session = ""
        self._live_turn_tools: dict[str, str] = {}
        self._chat_journal_turn_id = ""
        self._compaction_watch_lock = threading.RLock()
        self._compaction_watch_session = ""
        self._compaction_watch_stop: Optional[threading.Event] = None
        self._ide: Optional[Any] = None

    # -- wiring ------------------------------------------------------------
    def attach(self, win: webview.Window) -> None:
        self._window = win
        threading.Thread(target=_warm_usage, daemon=True).start()
        try:
            win.events.closed += lambda *args: (self.unwatch_project_session(),
                                           self.stop_compaction_watch(),
                                           self._opencode_projects.close(),
                                           self._close_ide(),
                                           _stop_copilot())
        except Exception:
            pass
        threading.Thread(target=_start_copilot, daemon=True).start()
        threading.Thread(target=self._watch_relayed_approvals, daemon=True).start()
        try:
            from freeda_app.runtime import approvals

            approvals.set_sink(self._approval_sink)
            approvals.on_close(self._approval_closer)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] approvals not attached: {exc}", flush=True)
        try:
            from freeda_app.runtime import assistant

            assistant.add_sink(self._sink)
            self._registered = True
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] assistant not attached: {exc}", flush=True)

    def home_html(self) -> str:
        """The static homepage HTML for the in-workspace Home view.

        The page is rendered in an iframe that covers the centre column; it has
        no prompt box, so the view is display-only. The owner's notifications are
        rendered into the header bell panel here, so the bell shows the current
        list each open.
        """
        page = _home_page()
        bell_rows, bell_unread = _notifications_bell_html()
        page = page.replace("<!--FREEDA_NOTIF_BELL_ROWS-->", bell_rows, 1)
        page = page.replace("<!--FREEDA_NOTIF_BELL_BADGE-->", str(bell_unread), 1)
        page = page.replace("<!--FREEDA_NOTIF_BELL_COUNT-->",
                            f"{bell_unread} unread" if bell_unread else "All read", 1)
        inbox = _gmail_inbox_html()
        page = page.replace("<!--FREEDA_INBOX-->", inbox["rows"], 1)
        page = page.replace("<!--FREEDA_INBOX_BADGE-->", inbox["badge"], 1)
        page = page.replace("<!--FREEDA_INBOX_MODE-->", inbox["mode"], 1)
        page = page.replace("<!--FREEDA_INBOX_REFRESH-->", inbox["refresh"], 1)
        page = page.replace("<!--FREEDA_INBOX_MORE-->", inbox.get("more", ""), 1)
        rrows, rdue = _reminders_html()
        page = page.replace("<!--FREEDA_REMINDERS-->", rrows, 1)
        page = page.replace("<!--FREEDA_REMINDERS_BADGE-->", f"{rdue} due", 1)
        career = _career_html()
        page = page.replace("<!--FREEDA_CAREER_STATUS-->", career["status_span"], 1)
        page = page.replace("<!--FREEDA_CAREER_SCORE-->", career["score"], 1)
        page = page.replace("<!--FREEDA_CAREER_ARC-->", career["arc"], 1)
        page = page.replace("<!--FREEDA_CAREER_COUNT-->", career["count"], 1)
        page = page.replace("<!--FREEDA_CAREER_ROLE-->", career["role"], 1)
        page = page.replace("<!--FREEDA_CAREER_SUBTEXT-->", career["subtext"], 1)
        page = page.replace("<!--FREEDA_CAREER_DRAWER-->", career["drawer"], 1)
        page = page.replace("<!--FREEDA_CAREER_BADGE-->", career["badge"], 1)
        page = page.replace("<!--FREEDA_CAREER_ROWS-->", career["rows"], 1)
        page = page.replace("<!--FREEDA_CAREER_CARDS-->", career["cards"], 1)
        page = page.replace("<!--FREEDA_CAREER_ACTIVE_BADGE-->", career["active_badge"], 1)
        tasks = _tasks_html()
        counts = tasks["counts"]
        page = page.replace("<!--FREEDA_TASKS_COUNT-->", f"{counts['open']} open", 1)
        page = page.replace("<!--FREEDA_TASKS_ALL-->", str(counts["open"]), 1)
        page = page.replace("<!--FREEDA_TASKS_FREEDA-->", str(counts["freeda"]), 1)
        page = page.replace("<!--FREEDA_TASKS_ME-->", str(counts["me"]), 1)
        badge = (f"{counts['open']} open"
                 + (f" · {counts['overdue']} overdue" if counts["overdue"] else ""))
        page = page.replace("<!--FREEDA_TASKS_BADGE-->", badge, 1)
        page = page.replace("<!--FREEDA_GOALS_BADGE-->", f"{counts['goals']} active", 1)
        page = page.replace("<!--FREEDA_GOALS-->", tasks["goals"], 1)
        page = page.replace("<!--FREEDA_TASKS_FREEDA-->", tasks["freeda"], 1)
        page = page.replace("<!--FREEDA_TASKS_ME-->", tasks["me"], 1)
        page = page.replace("<!--FREEDA_GOAL_OPTIONS-->", tasks["goal_options"], 1)
        page = page.replace("<!--FREEDA_AK5_BOARD_CARD-->", tasks["ak5_board"], 1)
        page = page.replace("<!--FREEDA_BRIEF-->", _brief_card_html(), 1)
        calendar = _calendar_html()
        page = page.replace("<!--FREEDA_CALENDAR-->", calendar["rows"], 1)
        page = page.replace("<!--FREEDA_CALENDAR_BADGE-->", calendar["badge"], 1)
        page = page.replace("<!--FREEDA_CALENDAR_DATE-->", calendar["date"], 1)
        page = page.replace("<!--FREEDA_CALENDAR_REFRESH-->", calendar.get("refresh", "0"), 1)
        page = page.replace("<!--FREEDA_HOME_ORB-->", _home_orb_page(), 1)
        return page

    def notifications_delete(self, nid: str = "") -> dict[str, Any]:
        """Delete one Home notification (owner only); the widget calls this."""
        return self._notification_action("delete", nid)

    def notifications_mark_read(self, nid: str = "") -> dict[str, Any]:
        """Mark one Home notification read (owner only)."""
        return self._notification_action("read", nid)

    def notifications_mark_all_read(self) -> dict[str, Any]:
        """Mark every Home notification read (owner only)."""
        return self._notification_action("read_all", "")

    def outlook_calendar_refresh(self) -> dict[str, Any]:
        """Refresh today's Outlook events for the Home calendar widget (owner only)."""
        if not m365_session.enabled():
            return {"ok": False, "error": "the Microsoft 365 account is off"}
        if not m365_session.available() or m365_session.owner_only_error():
            return {"ok": False, "error": m365_session.setup_hint() or "not ready"}
        snap = _outlook_calendar_fetch()
        return {"ok": not snap.get("error"), "count": len(snap.get("rows") or []),
                "error": snap.get("error") or ""}

    def google_calendar_refresh(self) -> dict[str, Any]:
        """Refresh today's Google Calendar events for the Home calendar widget."""
        if not google_calendar.enabled():
            return {"ok": False, "error": "Google Calendar is off (FREEDA_GOOGLE_CALENDAR=0)"}
        if not google_calendar.available():
            return {"ok": False,
                    "error": google_calendar.setup_hint() or "Google Calendar is not connected."}
        snap = _google_calendar_fetch()
        return {"ok": not snap.get("error"), "count": len(snap.get("rows") or []),
                "error": snap.get("error") or ""}

    def inbox_refresh(self) -> dict[str, Any]:
        """Refresh the Home inbox caches (Gmail, and Outlook when enabled).

        Runs on a bridge thread, so a network read never blocks the UI. A no-op
        when the feature flag is off or Gmail is not configured.
        """
        if not gmail_inbox.enabled():
            return {"ok": False, "error": "the Home inbox is off (FREEDA_HOME_INBOX=0)"}
        if not gmail_inbox.available():
            return {"ok": False,
                    "error": gmail_inbox.setup_hint() or "Gmail is not connected."}
        snap = _inbox_cache_fetch()
        count = len(snap.get("rows") or [])
        error = snap.get("error") or ""
        if outlook_inbox.enabled() and outlook_inbox.available():
            osnap = _outlook_inbox_fetch()
            count += len(osnap.get("rows") or [])
            error = error or (osnap.get("error") or "")
        return {"ok": not error, "count": count, "error": error}

    @staticmethod
    def _notification_action(action: str, nid: str) -> dict[str, Any]:
        try:
            from freeda_core import access, notifications as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "unread": 0}
        try:
            if action == "delete":
                ok = store.delete(access.OWNER_LOCAL, str(nid or ""))
            elif action == "read":
                ok = store.mark_read(access.OWNER_LOCAL, str(nid or ""))
            else:
                store.mark_all_read(access.OWNER_LOCAL)
                ok = True
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), "unread": store.unread_count()}
        return {"ok": bool(ok), "unread": store.unread_count()}

    # -- career (Home career widgets) -------------------------------------
    def career_shortlist(self, jid: str = "") -> dict[str, Any]:
        """Move a job to the shortlist (owner only); the widget calls this."""
        return self._career_action("shortlist", jid)

    def career_dismiss(self, jid: str = "") -> dict[str, Any]:
        """Dismiss a job so it never comes back (owner only)."""
        return self._career_action("dismiss", jid)

    def career_add_link(self, url: str = "") -> dict[str, Any]:
        """Fetch, score and add one pasted job link (owner only); the widget calls this."""
        return self._career_action("add_link", "", {"url": url})

    def career_role_detail(self, jid: str = "") -> dict[str, Any]:
        """Deterministic data for the role modal's About tab (owner only).

        No model call and no browser. Generated insights (salary estimate, a day
        in the role, gaps, learning) arrive in a later slice behind a Generate
        button; this method returns only what the store and the draft check hold.
        """
        try:
            from freeda_core import career
            from freeda_core.career import store, tailor
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        job = store.get(str(jid or ""))
        if job is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        check = tailor.read_check(job.get("id")) or {}
        files: list[dict[str, Any]] = []
        folder = tailor.application_dir(str(job.get("id") or ""))
        for name in ("cv.md", "cover.md", "answers.json", "job.json"):
            path = folder / name
            if path.is_file():
                files.append({"name": name, "chars": path.stat().st_size})
        drafts: dict[str, str] = {}
        for name in ("cv.md", "cover.md"):
            path = folder / name
            if path.is_file():
                try:
                    drafts[name] = path.read_text(encoding="utf-8")
                except OSError:
                    pass
        state = str(job.get("state") or "new")
        reasons = [str(reason) for reason in (job.get("reasons") or []) if str(reason).strip()]
        flagged = [str(item) for item in (check.get("flagged") or []) if str(item).strip()]
        try:
            from freeda_core.career import insights as career_insights
            cached = career_insights.read(str(job.get("id") or ""))
        except Exception:  # noqa: BLE001 - the About tab must render without it
            cached = None
        form = None
        try:
            form_path = folder / "form.json"
            if form_path.is_file():
                form = json.loads(form_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            form = None
        return {
            "ok": True,
            "id": job.get("id"),
            "title": job.get("title") or "(no title)",
            "company": job.get("company") or "",
            "location": job.get("location") or "",
            "url": job.get("canonical_url") or job.get("url") or "",
            "score": job.get("score"),
            "state": state,
            "source": job.get("source") or "",
            "posted_at": job.get("posted_at") or "",
            "reasons": reasons,      # the match details / pros
            "gaps": [],              # not stored; generated insights fill this later
            "cons": [],              # not stored; generated insights fill this later
            "check": {"ok": bool(check.get("ok")), "flagged": flagged},
            "tailored": state in ("tailored", "applied") and bool(check.get("ok")),
            "files": files,
            "drafts": drafts,
            "insights": cached,
            "insights_error": "",
            "form": form,
            "form_error": "",
        }

    def career_save_drafts(self, jid: str = "", cv: str = "", cover: str = "") -> dict[str, Any]:
        """Save edited job-local drafts and re-run the fact check (owner only).

        Never touches the master CV. Returns the refreshed role detail so the
        open modal can re-render; a failing check makes the job ``shortlisted``
        again, so Apply is refused until it passes.
        """
        try:
            from freeda_core import career
            from freeda_core.career import store, tailor
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        if store.get(str(jid or "")) is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        try:
            if str(cv or "").strip():
                tailor.write_draft(jid, "cv.md", cv)
            if str(cover or "").strip():
                tailor.write_draft(jid, "cover.md", cover)
            result = tailor.recheck(jid)
        except (ValueError, KeyError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        detail = self.career_role_detail(jid)
        if isinstance(detail, dict) and detail.get("ok"):
            detail["check"] = {"ok": bool(result["ok"]), "flagged": result["flagged"]}
            detail["tailored"] = bool(result["ok"])
        return detail

    def career_generate_insights(self, jid: str = "") -> dict[str, Any]:
        """Generate and cache role insights on demand (owner only, one click).

        Returns the full role detail (so the open modal can re-render) with
        ``insights`` set, or ``insights_error`` when generation fails. Nothing is
        generated unless this method is called; the cache is reused on open.
        """
        try:
            from freeda_core import career
            from freeda_core.career import insights as career_insights
            from freeda_core.career import profile as prof, store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        job = store.get(str(jid or ""))
        if job is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        result = career_insights.generate(job, prof.read_cv())
        detail = self.career_role_detail(jid)
        if not isinstance(detail, dict) or not detail.get("ok"):
            return detail if isinstance(detail, dict) else {"ok": False, "error": "detail failed"}
        if result.get("valid"):
            career_insights.write(jid, result)
            detail["insights"] = result
        else:
            detail["insights_error"] = str(result.get("error") or "generation failed")
        return detail

    def career_preview_form(self, jid: str = "", refresh: bool = False) -> dict[str, Any]:
        """Snapshot the application form headlessly (cached) and return the detail.

        No window opens and nothing is submitted; values are planned from the
        profile and the tailored files. Owner only.
        """
        try:
            from freeda_core import career
            from freeda_core.career import store
            from freeda_app.integrations import career_browser
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        if store.get(str(jid or "")) is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        result = career_browser.preview(str(jid), refresh=bool(refresh))
        detail = self.career_role_detail(jid)
        if isinstance(detail, dict) and detail.get("ok"):
            detail["form"] = result if result.get("ok") else None
            detail["form_error"] = ("" if result.get("ok")
                                    else str(result.get("error") or "preview failed"))
        return detail

    #: Live apply runs started from the UI, keyed by job id.
    _APPLY_THREADS: dict[str, Any] = {}

    def career_apply_start(self, jid: str = "", overrides: Any = None) -> dict[str, Any]:
        """Start the existing two-card apply flow for one tailored job (owner only).

        Runs in a background thread so the bridge call returns at once; the
        approval cards reach this workspace window through the broker, and the
        outcome is written to ``fill.json``. Requires ``FREEDA_CAREER_APPLY``.
        """
        import threading

        try:
            from freeda_core import career
            from freeda_core.career import store, tailor
            from freeda_app.integrations import career_browser
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        if not career_browser.enabled():
            return {"ok": False, "error": "career apply is disabled (FREEDA_CAREER_APPLY=0)"}
        job = store.get(str(jid or ""))
        if job is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        if str(job.get("state")) not in ("tailored", "applied"):
            return {"ok": False, "error": "tailor the job and pass the check first"}
        if not tailor.passed(str(jid)):
            return {"ok": False, "error": "the draft has not passed the fact check"}
        chosen: dict[str, str] = {}
        if isinstance(overrides, dict):
            chosen = {str(key): str(value) for key, value in overrides.items()
                      if str(value).strip()}
        elif isinstance(overrides, str) and overrides.strip():
            try:
                parsed = json.loads(overrides)
                if isinstance(parsed, dict):
                    chosen = {str(key): str(value) for key, value in parsed.items()
                              if str(value).strip()}
            except (ValueError, TypeError):
                chosen = {}
        running = WorkspaceApi._APPLY_THREADS.get(str(jid))
        if running is not None and running.is_alive():
            return {"ok": True, "status": "running"}

        def _run() -> None:
            try:
                career_browser.start(str(jid), overrides=chosen)
            except Exception:  # noqa: BLE001 - the outcome lands in fill.json
                pass

        thread = threading.Thread(target=_run, daemon=True,
                                  name=f"career-apply-{str(jid)[:8]}")
        WorkspaceApi._APPLY_THREADS[str(jid)] = thread
        thread.start()
        return {"ok": True, "status": "started"}

    @staticmethod
    def _career_action(action: str, jid: str,
                       extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        try:
            from freeda_core import career
            from freeda_core.career import store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        try:
            if action == "add_link":
                import asyncio

                from freeda_core.career import link
                row = asyncio.run(link.add(str((extra or {}).get("url") or "")))
                return {"ok": bool(row), "job": row}
            if action == "shortlist":
                ok = store.set_state(str(jid or ""), "shortlisted")
            else:
                ok = store.dismiss(str(jid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc)}
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": bool(ok)}

    def reminders_add(self, text: str = "", due: str = "") -> dict[str, Any]:
        """Add one Home reminder (owner only); ``due`` is ISO 8601, HH:MM, or empty."""
        return self._reminder_action("add", "", {"text": text, "due": due})

    def reminders_done(self, rid: str = "") -> dict[str, Any]:
        return self._reminder_action("done", rid, {})

    def reminders_undo(self, rid: str = "") -> dict[str, Any]:
        return self._reminder_action("undo", rid, {})

    def reminders_snooze(self, rid: str = "", minutes: float = 60) -> dict[str, Any]:
        return self._reminder_action("snooze", rid, {"minutes": minutes})

    def reminders_delete(self, rid: str = "") -> dict[str, Any]:
        return self._reminder_action("delete", rid, {})

    # -- task planner (Home tasks widget) ---------------------------------
    def tasks_add(self, text: str = "", assignee: str = "me", cadence: str = "once",
                  due: str = "", goal: str = "", project: str = "",
                  priority: str = "normal") -> dict[str, Any]:
        """Add one Home task; ``due`` is epoch, ISO 8601, YYYY-MM-DD or HH:MM."""
        return self._task_action("add", "", {
            "text": text, "assignee": assignee, "cadence": cadence, "due": due,
            "goal": goal, "project": project, "priority": priority})

    def tasks_done(self, tid: str = "") -> dict[str, Any]:
        return self._task_action("done", tid, {})

    def tasks_undo(self, tid: str = "") -> dict[str, Any]:
        return self._task_action("undo", tid, {})

    def tasks_assign(self, tid: str = "", assignee: str = "") -> dict[str, Any]:
        return self._task_action("assign", tid, {"assignee": assignee})

    def tasks_delete(self, tid: str = "") -> dict[str, Any]:
        return self._task_action("delete", tid, {})

    def tasks_goal_add(self, text: str = "", kind: str = "project",
                       due: str = "") -> dict[str, Any]:
        """Add one Home goal (product/project/personal) with an optional deadline."""
        return self._task_action("add_goal", "", {"text": text, "kind": kind, "due": due})

    def tasks_goal_delete(self, gid: str = "") -> dict[str, Any]:
        return self._task_action("delete_goal", gid, {})

    # -- calendar (Home Calendar & Meetings widget) -----------------------
    def calendar_add(self, title: str = "", start: str = "",
                     duration_minutes: float = 60, location: str = "",
                     notes: str = "", link: str = "",
                     all_day: bool = False) -> dict[str, Any]:
        """Add one event; ``start`` is epoch, ISO 8601, YYYY-MM-DD or HH:MM."""
        return self._calendar_action("add", "", {
            "title": title, "start": start, "duration_minutes": duration_minutes,
            "location": location, "notes": notes, "link": link, "all_day": all_day})

    def calendar_delete(self, cid: str = "") -> dict[str, Any]:
        return self._calendar_action("delete", cid, {})

    @classmethod
    def _calendar_action(cls, action: str, cid: str,
                         extra: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        try:
            from freeda_core import access, calendar as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "today": 0}
        owner = access.OWNER_LOCAL
        try:
            if action == "add":
                start = cls._resolve_due_text(extra.get("start"), _time.time())
                duration = extra.get("duration_minutes")
                minutes = float(duration) if duration not in (None, "") else 60.0
                store.add(owner, str(extra.get("title") or ""), start,
                          duration_minutes=minutes,
                          all_day=bool(extra.get("all_day")),
                          location=str(extra.get("location") or ""),
                          link=str(extra.get("link") or ""),
                          notes=str(extra.get("notes") or ""))
                ok = True
            else:
                ok = store.delete(owner, str(cid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        return {"ok": bool(ok), **store.summary()}

    @classmethod
    def _resolve_due_optional(cls, raw: Any, now: float) -> Optional[int]:
        """A due epoch, or ``None`` when empty (a task need not have a deadline)."""
        text = str(raw or "").strip()
        if not text:
            return None
        return cls._resolve_due_text(text, now)

    @classmethod
    def _task_action(cls, action: str, tid: str, extra: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        try:
            from freeda_core import access, tasks as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        owner = access.OWNER_LOCAL
        try:
            if action == "add":
                store.add(owner, str(extra.get("text") or ""),
                          assignee=str(extra.get("assignee") or "me"),
                          cadence=str(extra.get("cadence") or "once"),
                          due=cls._resolve_due_optional(extra.get("due"), _time.time()),
                          goal=str(extra.get("goal") or ""),
                          project=str(extra.get("project") or ""),
                          priority=str(extra.get("priority") or "normal"))
                ok = True
            elif action == "done":
                store.complete(owner, str(tid or ""))
                ok = True
            elif action == "undo":
                store.reopen(owner, str(tid or ""))
                ok = True
            elif action == "assign":
                store.assign(owner, str(tid or ""), str(extra.get("assignee") or "me"))
                ok = True
            elif action == "add_goal":
                store.add_goal(owner, str(extra.get("text") or ""),
                               kind=str(extra.get("kind") or "project"),
                               due=cls._resolve_due_optional(extra.get("due"), _time.time()))
                ok = True
            elif action == "delete_goal":
                ok = store.delete_goal(owner, str(tid or ""))
            else:
                ok = store.delete(owner, str(tid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        return {"ok": bool(ok), **store.summary()}

    @staticmethod
    def _resolve_due_text(raw: Any, now: float) -> int:
        """A due epoch from an epoch, an ISO 8601 string, or a clock time (HH:MM[ AM])."""
        from datetime import datetime

        text = str(raw or "").strip()
        if not text:
            return int(now) + 3600
        try:
            return int(float(text))
        except ValueError:
            pass
        try:
            return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
        for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
            try:
                clock = datetime.strptime(text, fmt)
            except ValueError:
                continue
            when = datetime.fromtimestamp(now).replace(
                hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
            ts = int(when.timestamp())
            return ts + 86400 if ts <= now else ts
        return int(now) + 3600

    @classmethod
    def _reminder_action(cls, action: str, rid: str, extra: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        try:
            from freeda_core import access, reminders as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "due": 0}
        owner = access.OWNER_LOCAL
        try:
            if action == "add":
                due = cls._resolve_due_text(extra.get("due"), _time.time())
                store.add(owner, str(extra.get("text") or ""), due)
                ok = True
            elif action == "done":
                ok = store.set_done(owner, str(rid or ""), True)
            elif action == "undo":
                ok = store.set_done(owner, str(rid or ""), False)
            elif action == "snooze":
                raw = extra.get("minutes")
                minutes = int(float(raw)) if raw not in (None, "") else store.DEFAULT_SNOOZE_MINUTES
                store.snooze(owner, str(rid or ""), minutes)
                ok = True
            else:
                ok = store.delete(owner, str(rid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), "due": store.due_count()}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), "due": store.due_count()}
        return {"ok": bool(ok), "due": store.due_count()}

    def detach(self) -> None:
        self._close_ide()
        try:
            from freeda_app.runtime import approvals

            approvals.clear_sink(self._approval_sink)
            approvals.off_close(self._approval_closer)
            # A card nobody can answer must not leave a tool waiting: deny it.
            approvals.deny_all("the Freeda workspace was closed")
        except Exception:
            pass
        if not self._registered:
            return
        try:
            from freeda_app.runtime import assistant

            assistant.remove_sink(self._sink)
        except Exception:
            pass
        self._registered = False

    def set_presenter(self, fn: Optional[Any]) -> None:
        """Register a callback that raises the window before a card is shown."""
        self._presenter = fn

    def sync_state(self) -> None:
        """Push the current Freeda mode into a freshly loaded page."""
        # Sessions do not depend on assistant being configured, so populate the
        # sidebar before anything that can bail out.
        self._js("window.FreedaBridge && FreedaBridge.refreshSessions && "
                 "FreedaBridge.refreshSessions()")
        self._js("window.FreedaBridge && FreedaBridge.refreshProjects && "
                 "FreedaBridge.refreshProjects()")
        try:
            from freeda_app.runtime import assistant

            m = assistant.get_modes()
        except Exception:
            return
        mode = ("code" if m.get("code") else
                "work" if m.get("work") else
                "plan" if m.get("brain") else "chat")
        self._js(f"window.FreedaBridge && FreedaBridge.setMode({json.dumps(mode)})")
        voice = os.environ.get("FREEDA_TTS", "1") != "0"
        self._js(f"window.FreedaBridge && FreedaBridge.setVoice({json.dumps(voice)})")

    def get_tools(self, mode: str) -> dict[str, Any]:
        """Tools the agent would get for a mode, merged with config metadata."""
        from freeda_app.runtime import context as ctx

        mode = str(mode or "").strip().lower()
        if mode != "terminal" and mode not in self._TOGGLES:
            mode = "work"
        if mode == "terminal":
            # The terminal is its own device mode, outside the orb toggles.
            modes = {"terminal"}
        else:
            b, w, c = self._TOGGLES[mode]
            modes = ctx.active_modes_from_toggles(b, w, c)
        note = ctx.ui_note(mode)
        if mode == "code":
            note = self._code_tools_note() or note
        try:
            from freeda_app.runtime import assistant

            client = getattr(assistant.Z, "c", None)
            if client is None:
                raise RuntimeError("model client not ready")
            discovered = client.describe_tools(modes)
        except Exception as exc:
            print(f"[workspace] tools for {mode} failed: {exc}", flush=True)
            return {"mode": mode, "tools": [], "missing": [],
                    "note": note or f"Tools unavailable: {exc}"}

        snapshot = ctx.tools_snapshot(modes, discovered)
        return {"mode": mode, "note": note, **snapshot}

    _CODE_TOOL_NOTES = {
        "opencode": "OpenCode runs this turn with its own tools via `opencode run`.",
        "copilot": "GitHub Copilot runs this turn with its own tools via the Copilot SDK.",
        "codex": "OpenAI Codex runs this turn with its own tools via `codex app-server`.",
    }

    def _code_tools_note(self) -> str:
        """Tools-panel text for code mode, naming the selected backend."""
        try:
            from freeda_app.runtime import code_backend

            text = self._CODE_TOOL_NOTES.get(code_backend.backend(), "")
        except Exception:
            return ""
        return (text + " Freeda's own tools aren't used; edits and commands ask "
                "for approval here.") if text else ""

    def model_info(self, mode: str = "") -> dict[str, Any]:
        """The model the next turn will use in a mode, for the Model widget.

        Reads the same chain ordering the turn loop walks, so the panel shows
        what will actually run rather than a fixed default. Code mode reports
        the OpenCode model instead; Copilot and Codex models come from the
        backend chip, which the page already tracks.
        """
        from freeda_app.runtime import brains
        from freeda_app.runtime import context as ctx

        mode = str(mode or "").strip().lower()
        if mode == "terminal":
            brain = "terminal"
            info: dict[str, Any] = {"mode": "terminal", "brain": brain}
        else:
            if mode not in self._TOGGLES:
                mode = "work"
            b, w, c = self._TOGGLES[mode]
            brain = ctx.brain_for_modes(ctx.active_modes_from_toggles(b, w, c))
            info = {"mode": mode, "brain": brain}
        if brain == "code":
            # The exact `--model` the next OpenCode turn passes (env override,
            # forced model, or the code brain's next candidate).
            info["opencode"] = ""
            client = self._client()
            if client is not None and hasattr(client, "_opencode_provider"):
                try:
                    info["opencode"] = str(client._opencode_provider().model or "")
                except Exception as exc:
                    print(f"[workspace] opencode next model: {exc}", flush=True)
            if not info["opencode"]:
                try:
                    from freeda_app.runtime import opencode_model

                    info["opencode"] = opencode_model.get_opencode_model() or ""
                except Exception as exc:
                    print(f"[workspace] opencode model: {exc}", flush=True)
            return info
        try:
            cand = brains.upcoming(brain)
        except Exception as exc:
            print(f"[workspace] model info for {mode}: {exc}", flush=True)
            return {**info, "error": f"{type(exc).__name__}: {exc}"}
        if cand is None:
            return info
        info.update({
            "provider": cand.provider,
            "model": cand.model,
            "label": cand.label,
            "srv": cand.endpoint,
        })
        return info

    def terminal_info(self) -> dict[str, Any]:
        """Terminal mode's model chain and toolset, for its diagnostics widget.

        The terminal keeps its own mode on the Mac, so this reads the
        ``terminal`` brain and the terminal mode's tool list without moving the
        workspace's mode.
        """
        from freeda_app.runtime import brains
        from freeda_app.runtime import context as ctx

        data: dict[str, Any] = {
            "mode": "terminal",
            "brain": "terminal",
            "label": ctx.label_for_mode("terminal"),
            "tools": 0,
            "chain": [],
            "note": ctx.ui_note("terminal"),
        }
        try:
            snapshot = self.get_tools("terminal")
            data["tools"] = len(snapshot.get("tools") or [])
            data["missing"] = len(snapshot.get("missing") or [])
            data["note"] = snapshot.get("note") or data["note"]
        except Exception as exc:  # noqa: BLE001 - a widget never fails
            print(f"[workspace] terminal tools: {exc}", flush=True)
        try:
            health = brains.health("terminal")
            # One row per model: a provider key pool expands into several
            # candidates, and the widget should not repeat the same model.
            rows: dict[tuple[str, str], dict[str, Any]] = {}
            for cand in brains.chain("terminal"):
                state = health.get(cand.id) or {}
                row = rows.setdefault((cand.provider, cand.model), {
                    "provider": cand.provider,
                    "model": cand.model,
                    "label": f"{cand.provider}/{cand.model}",
                    "available": False,
                    "cooldown_s": 0,
                })
                if state.get("available", True):
                    row["available"] = True
                    row["cooldown_s"] = 0
                elif not row["available"]:
                    row["cooldown_s"] = max(
                        row["cooldown_s"], round(float(state.get("cooldown_s") or 0)))
            data["chain"] = list(rows.values())
        except Exception as exc:  # noqa: BLE001
            data["error"] = f"{type(exc).__name__}: {exc}"
        try:
            cand = brains.upcoming("terminal")
            if cand is not None:
                data.update({"provider": cand.provider, "model": cand.model,
                             "model_label": f"{cand.provider}/{cand.model}",
                             "srv": cand.endpoint})
        except Exception as exc:  # noqa: BLE001
            print(f"[workspace] terminal model: {exc}", flush=True)
        return data

    def set_terminal_brain(self, provider: str, model: str = "") -> dict[str, Any]:
        """Make a chain candidate the terminal brain's head."""
        try:
            from freeda_app.runtime import brains

            brains.set_head("terminal", str(provider or "").strip(),
                            model=(str(model or "").strip() or None))
            return {"ok": True, **self.terminal_info()}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def reset_terminal_brain(self) -> dict[str, Any]:
        """Clear the terminal brain's failure cooldowns."""
        try:
            from freeda_app.runtime import brains

            brains.reset_cooldowns("terminal")
            return {"ok": True, **self.terminal_info()}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    # -- sessions ----------------------------------------------------------
    def list_projects(self) -> dict[str, Any]:
        """Return known OpenCode projects for the workspace sidebar."""
        try:
            return self._opencode_projects.list_projects()
        except Exception as exc:
            message = f"Could not load OpenCode projects: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "projects": []}

    def list_project_sessions(self, project_id: str, folder: str = "") -> dict[str, Any]:
        """Return one project's sessions: OpenCode's own, plus Freeda
        conversations that so far ran only on Copilot in that folder."""
        try:
            data = self._opencode_projects.list_sessions(str(project_id or ""))
        except Exception as exc:
            message = f"Could not load OpenCode sessions: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "sessions": []}
        try:
            self._weave_session_list(data, str(folder or ""))
        except Exception as exc:
            print(f"[workspace] code conversations: {exc}", flush=True)
        return data

    _CONV_PREFIX = CONV_PREFIX

    def _weave_session_list(self, data: dict[str, Any], folder: str) -> None:
        weave_code_conversations(data, folder)

    def delete_project_session(self, session_id: str) -> dict[str, Any]:
        """Delete one OpenCode session from the workspace project browser."""
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working; try again when the turn finishes."}
        session_id = str(session_id or "")
        if session_id.startswith(self._CONV_PREFIX):
            from freeda_app.runtime import code_backend

            if code_backend.delete_conversation(session_id[len(self._CONV_PREFIX):]):
                return {"ok": True}
            return {"ok": False, "error": "That conversation no longer exists."}
        try:
            self._opencode_projects.delete_session(str(session_id or ""))
            return {"ok": True}
        except Exception as exc:
            message = f"Could not delete OpenCode session: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message}

    def set_backend_session(self, conversation: str, backend: str,
                            session_id: str) -> dict[str, Any]:
        """JS -> Python: pin a conversation to a chosen backend session.

        The supported way to return a project session to a native session it is
        already linked to (``adopt`` only re-points sessions it has never seen),
        and the way to keep the pointer there. Returns the session now in use.
        """
        from freeda_app.runtime import code_backend

        conv = str(conversation or "")
        if conv.startswith(self._CONV_PREFIX):
            conv = conv[len(self._CONV_PREFIX):]
        backend = str(backend or "").strip().lower()
        session_id = str(session_id or "").strip()
        if not conv or not session_id or backend not in code_backend.BACKENDS:
            return {"ok": False,
                    "error": "a conversation, a known backend and a session are required"}
        pinned = code_backend.set_backend_session(conv, backend, session_id)
        if not pinned:
            return {"ok": False, "error": "could not set the session"}
        self._log(f"{backend} session -> {session_id}")
        return {"ok": True, "conversation": conv, "backend": backend,
                "session": pinned}

    # -- Usage metrics -------------------------------------------------------
    def usage_summary(self, opts: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Filtered token/context usage for the Usage panel."""
        opts = opts if isinstance(opts, dict) else {}
        try:
            from freeda_app.runtime import usage_metrics

            current = opts.get("current") if isinstance(opts.get("current"), dict) else None
            data = usage_metrics.summary(
                scope=str(opts.get("scope") or "all"),
                current=current,
                source=str(opts.get("source") or "all"),
                model=str(opts.get("model") or ""),
                days=float(opts.get("days") or 0),
                session=str(opts.get("session") or ""),
                session_source=str(opts.get("session_source") or ""),
            )
            return {"ok": True, **data}
        except Exception as exc:
            print(f"[workspace] usage summary: {exc}", flush=True)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def open_project_session(self, session_id: str, folder: str = "") -> dict[str, Any]:
        """Show a project session and continue it on the next code turn.

        The session's Freeda conversation becomes current, so whichever code
        backend is selected picks up this exact session (Copilot is handed the
        OpenCode history and vice versa). Copilot turns are woven in.
        """
        session_id = str(session_id or "")
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working."}
        if session_id.startswith(self._CONV_PREFIX):
            return self._open_conversation(session_id[len(self._CONV_PREFIX):], folder)
        try:
            data = self._opencode_projects.session_transcript(session_id)
            if isinstance(data, dict) and data.get("ok"):
                data["context"] = _usage_context("opencode", session_id)
        except Exception as exc:
            message = f"Could not load OpenCode session: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "items": []}
        if isinstance(data, dict) and str(data.get("parentID") or ""):
            # A subagent child session is read-only; opening it would link the
            # child and move the conversation's session pointer (incident 001).
            return {"ok": False, "conversation": "", "items": [],
                    "error": "That is a subagent session; open its parent session instead."}
        try:
            from freeda_app.runtime import code_backend

            conv, _created = code_backend.adopt("opencode", session_id, folder)
            # Turns typed in OpenCode itself join the shared log, so Copilot
            # sees them after a switch.
            synced = code_backend.sync_native(
                conv, "opencode",
                self._opencode_projects.native_rows(self._opencode_projects.cached_messages(session_id)))
            self._continue_code(conv)
            data["conversation"] = conv
            if synced:
                self._log(f"shared log: +{synced} OpenCode messages")
        except Exception as exc:
            print(f"[workspace] could not bind session {session_id}: {exc}", flush=True)
        return data

    def _continue_code(self, conv: str) -> None:
        """Make the next code turn go to ``conv`` rather than a resumed chat."""
        self._open_conv = str(conv or "")
        self._chat_title = ""
        client = self._client()
        if client is not None and hasattr(client, "unpin_resumed"):
            client.unpin_resumed()

    @staticmethod
    def _history_text_key(value: Any) -> str:
        return " ".join(str(value or "").split()).casefold()

    def _opencode_history_rows(self, session_ids: list[str]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for session_id in session_ids:
            try:
                entry = self._opencode_projects._transcript_entry(session_id, refresh=True)
            except Exception as exc:
                print(f"[workspace] OpenCode history {session_id}: {type(exc).__name__}: {exc}",
                      flush=True)
                continue
            messages.extend(m for m in entry.get("messages") or []
                            if isinstance(m, dict) and m.get("type") != "woven")
        messages.sort(key=self._opencode_projects._created)
        rows: list[dict[str, Any]] = []
        text_parts: list[str] = []
        blocks: list[dict[str, Any]] = []

        def append_block(kind: str, text: str) -> None:
            if text and blocks and blocks[-1].get("type") == kind:
                blocks[-1]["text"] += text
            elif text:
                blocks.append({"type": kind, "text": text})

        def flush() -> None:
            text = "\n\n".join(part.strip() for part in text_parts if part.strip()).strip()
            if text or blocks:
                rows.append({"text": text, "blocks": list(blocks), "model": ""})
            text_parts.clear()
            blocks.clear()

        for msg in messages:
            kind = str(msg.get("type") or "").lower()
            if kind == "user":
                flush()
            elif kind == "assistant":
                for part in msg.get("content") or []:
                    if not isinstance(part, dict):
                        continue
                    part_type = str(part.get("type") or "").lower()
                    if part_type == "text":
                        text = str(part.get("text") or "")
                        if text.strip():
                            text_parts.append(text)
                            append_block("text", text)
                    elif part_type == "reasoning":
                        append_block("reasoning", str(part.get("text") or ""))
                    elif part_type == "tool":
                        item = self._opencode_projects._tool_item(part)
                        blocks.append({"type": "tool", "id": item.get("id", ""),
                                       "name": item.get("name", "tool"),
                                       "args": item.get("args") or {},
                                       "result": item.get("result") or "",
                                       "error": bool(item.get("error")),
                                       "status": item.get("status") or "unknown"})
                    elif part_type:
                        blocks.append({"type": "event", "label": part_type,
                                       "payload": part,
                                       "icon": "activity", "tone": "info"})
                if msg.get("error"):
                    blocks.append({"type": "event", "label": "OpenCode error",
                                   "detail": str(msg.get("error")), "icon": "alert", "tone": "error"})
            elif kind == "compaction":
                blocks.append({"type": "compaction",
                               "summary": str(msg.get("summary") or msg.get("text") or ""),
                               "meta": str(msg.get("reason") or "")})
            elif kind in {"synthetic", "model-switched", "agent-switched", "idle"}:
                items = self._opencode_projects._transcript_items([msg])
                for item in items:
                    if item.get("kind") in {"notice", "error", "compaction", "status"}:
                        label = str(item.get("label") or item.get("title") or "Event")
                        if label.startswith(("Model ·", "Model →")):
                            continue
                        block = {"type": item["kind"] if item["kind"] == "compaction" else "event",
                                 "label": label,
                                 "detail": item.get("detail") or item.get("message") or "",
                                 "icon": item.get("icon") or "activity",
                                 "tone": item.get("tone") or "info"}
                        blocks.append(block)
        flush()
        return rows

    def _native_history_rows(self, conv: str, backend: str) -> list[dict[str, Any]]:
        from freeda_app.runtime import code_backend

        key = (conv, backend)
        if key in self._native_history_cache:
            return self._native_history_cache[key]
        session_ids = code_backend.session_ids_for(conv, backend)
        history: list[dict[str, Any]] = []
        try:
            if backend == "opencode":
                history = self._opencode_history_rows(session_ids)
            elif backend == "copilot" and session_ids:
                from freeda_app.runtime import copilot_agent
                if copilot_agent.available():
                    agent = copilot_agent.agent()
                    for session_id in session_ids:
                        try:
                            history.extend(agent.history_rows(session_id))
                        except Exception as exc:
                            print(f"[workspace] Copilot history {session_id}: "
                                  f"{type(exc).__name__}: {exc}", flush=True)
            elif backend == "codex" and session_ids:
                from freeda_app.runtime import codex_agent
                if codex_agent.available():
                    agent = codex_agent.agent()
                    for session_id in session_ids:
                        try:
                            history.extend(agent.history_rows(session_id))
                        except Exception as exc:
                            print(f"[workspace] Codex history {session_id}: "
                                  f"{type(exc).__name__}: {exc}", flush=True)
        except Exception as exc:
            print(f"[workspace] native history {backend}/{conv}: {type(exc).__name__}: {exc}",
                  flush=True)
        self._native_history_cache[key] = history
        return history

    def _hydrate_conversation_page(self, conv: str, rows: list[dict[str, Any]]) -> None:
        by_backend: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            blocks = row.get("blocks") if isinstance(row.get("blocks"), list) else []
            has_detail = bool(row.get("reasoning")) or any(
                isinstance(block, dict)
                and str(block.get("type") or "") in {"reasoning", "tool", "event", "compaction"}
                for block in blocks)
            if row.get("role") == "assistant" and not has_detail:
                by_backend.setdefault(str(row.get("backend") or ""), []).append(row)
        for backend, assistant_rows in by_backend.items():
            native_rows = self._native_history_rows(conv, backend)
            unused = set(range(len(native_rows)))
            for index, row in enumerate(assistant_rows):
                source = self._history_text_key(row.get("content"))
                if not source or not unused:
                    continue
                scores = [(difflib.SequenceMatcher(None, source,
                           self._history_text_key(native_rows[i].get("text"))).ratio(), i)
                          for i in unused]
                score, match = max(scores, default=(0.0, -1))
                if score < 0.78:
                    # Native and canonical streams can differ in whitespace or
                    # combine adjacent assistant messages; preserve ordering as
                    # a fallback when both streams contain the same turn count.
                    ordered = sorted(unused)
                    if len(ordered) == len(assistant_rows) - index:
                        match = ordered[0]
                    else:
                        continue
                unused.discard(match)
                detailed = native_rows[match].get("blocks") or []
                existing = row.get("blocks") or []
                if detailed:
                    row["blocks"] = self._merge_native_blocks(existing, detailed)
                    if not row.get("reasoning"):
                        row["reasoning"] = "\n\n".join(
                            str(block.get("text") or "") for block in detailed
                            if block.get("type") == "reasoning")

    @staticmethod
    def _block_key(block: dict[str, Any]) -> tuple[Any, ...]:
        """Identity of a transcript block, used to dedupe native against canonical."""
        kind = str(block.get("type") or "")
        if kind in {"text", "reasoning"}:
            return kind, str(block.get("text") or "")
        if kind == "tool":
            return kind, str(block.get("id") or ""), str(block.get("name") or ""), \
                json.dumps(block.get("args") or {}, sort_keys=True, default=str)
        if kind == "compaction":
            return kind, str(block.get("summary") or "")
        return kind, str(block.get("label") or ""), str(block.get("detail") or "")

    @classmethod
    def _merge_native_blocks(cls, canonical: Any, detailed: Any) -> list[dict[str, Any]]:
        """Add a native row's extra blocks without reordering the canonical turn.

        The canonical log records a turn in stream order and its last text block
        is the reply. A backend can split one turn into several native messages
        (a timeout followed by an auto-continue), so the matched native row may
        begin mid-turn: its blocks are the continuation, not the whole turn.
        Prepending them moved the reply into the fold body and left a narration
        line as the visible answer (incident 012, decision 0112).

        Keep the canonical order and insert only the blocks the canonical log
        lacks, after the native block they followed. The canonical turn's final
        text block always stays last, so the reply stays the answer bubble.
        """
        base = [dict(b) for b in canonical if isinstance(b, dict)] \
            if isinstance(canonical, list) else []
        extra_blocks = [dict(b) for b in detailed if isinstance(b, dict)] \
            if isinstance(detailed, list) else []
        if not extra_blocks:
            return base
        index_of: dict[tuple[Any, ...], int] = {}
        for i, block in enumerate(base):
            index_of.setdefault(cls._block_key(block), i)
        before: list[dict[str, Any]] = []
        after: dict[int, list[dict[str, Any]]] = {}
        anchor = -1
        for block in extra_blocks:
            key = cls._block_key(block)
            if key in index_of:
                anchor = index_of[key]
                continue
            if anchor < 0:
                before.append(block)
            else:
                after.setdefault(anchor, []).append(block)
        if not before and not after:
            return base
        last = len(base) - 1
        keep_final_text = last >= 0 and str(base[last].get("type") or "") == "text"
        merged: list[dict[str, Any]] = list(before)
        for i, block in enumerate(base):
            if i == last and keep_final_text:
                # The canonical reply is the turn's answer; new detail belongs
                # in the fold above it, never after it.
                merged.extend(after.get(i, []))
                merged.append(block)
            else:
                merged.append(block)
                merged.extend(after.get(i, []))
        return merged

    def _conversation_page(self, rows: list[dict[str, Any]], cursor: int = 0,
                           turns_per_page: int = 8, conversation: str = "") -> dict[str, Any]:
        """Return a suffix or preceding page containing whole user turns."""
        total = len(rows)
        try:
            shown = max(0, min(total, int(cursor)))
        except (TypeError, ValueError):
            shown = 0
        end = total - shown if shown else total
        starts = [i for i, row in enumerate(rows[:end]) if row.get("role") == "user"]
        if not starts:
            start = 0
        else:
            start = starts[max(0, len(starts) - max(1, turns_per_page))]
        page = rows[start:end]
        if conversation:
            self._hydrate_conversation_page(conversation, page)
        return {"ok": True, "items": _OpenCodeProjectService._transcript_items(
                    _OpenCodeProjectService.woven_messages(
                        "", include_opencode=True, rows_override=page)),
                "cursor": total - start, "loaded_messages": len(page),
                "has_more": start > 0, "unreachable": False}

    @staticmethod
    def _recover_lost_turn(conv: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Fold a code turn the log lost to an error, a stop or a restart back in.

        A turn's user row is written before it runs and its assistant row only
        when it succeeds, so an interrupted turn leaves the prompt with nothing
        under it (incident 005). The live journal kept the turn's blocks, reply
        and end, so recover it on read. Best effort: a recovery failure must
        never break the history page.
        """
        try:
            from freeda_app.runtime import live_turn

            return live_turn.recover_turns(None, conv, rows)
        except Exception as exc:  # noqa: BLE001 - history must still render
            print(f"[workspace] recover {conv}: {exc}", flush=True)
            return rows

    def _open_conversation(self, conv: str, folder: str) -> dict[str, Any]:
        """Open the canonical cross-backend conversation from its shared log."""
        from freeda_app.runtime import code_backend

        rows = code_backend.read_turns(conv)
        rows = self._recover_lost_turn(conv, rows)
        if not rows:
            return {"ok": False, "error": "That conversation has no messages.", "items": []}
        page = self._conversation_page(rows, conversation=conv)
        code_backend.adopt_conversation(conv, folder)
        self._continue_code(conv)
        last = next((str(r.get("backend") or "") for r in reversed(rows)
                     if r.get("role") == "assistant"), "")
        cp_session = code_backend.session_for(conv, last)
        title = " ".join(next((r["content"] for r in rows if r.get("role") == "user"), "").split())[:80]
        return {"ok": True, "session": {"id": self._CONV_PREFIX + conv, "title": title},
                "items": page["items"], "cursor": page["cursor"],
                "has_more": page["has_more"],
                "loaded_messages": page["loaded_messages"], "conversation": conv,
                "model": None,
                "context": _usage_context(last, cp_session) if last and cp_session else None}

    def load_transcript_page(self, session_id: str, cursor: int = 0) -> dict[str, Any]:
        """Older messages for the open transcript, loaded as the user scrolls up."""
        session_id = str(session_id or "")
        if session_id.startswith("chat:"):
            try:
                from freeda_app.runtime import freeda_sessions as sessions

                name = session_id[len("chat:"):]
                data = sessions.open_session(name, cursor=cursor)
                return {"ok": True, **self._restore_failed_chat_activity(data)}
            except Exception as exc:
                return {"ok": False, "error": f"Could not load earlier chat turns: {exc}",
                        "items": [], "has_more": False}
        if session_id.startswith(self._CONV_PREFIX):
            try:
                from freeda_app.runtime import code_backend
                conv = session_id[len(self._CONV_PREFIX):]
                rows = self._recover_lost_turn(conv, code_backend.read_turns(conv))
                return self._conversation_page(rows, cursor, conversation=conv)
            except Exception as exc:
                return {"ok": False, "error": f"Could not load previous conversation: {exc}",
                        "items": [], "has_more": False}
        try:
            return self._opencode_projects.transcript_page(session_id, cursor)
        except Exception as exc:
            message = f"Could not load earlier turns: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "items": [], "has_more": False}

    # -- attachments -------------------------------------------------------
    def pick_attachments(self) -> dict[str, Any]:
        """Native file picker for the composer's paperclip."""
        win = self._window
        if win is None:
            return {"ok": False, "error": "No window.", "files": []}
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None)
        if kind is None:
            kind = getattr(webview, "OPEN_DIALOG", 10)
        try:
            paths = win.create_file_dialog(kind, allow_multiple=True) or []
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "files": []}
        from freeda_app.runtime import attachments

        files, errors = [], []
        for path in paths:
            try:
                files.append(attachments.describe(path))
            except Exception as exc:
                errors.append(str(exc))
        return {"ok": True, "files": files, "errors": errors}

    # -- in-app file dialog ------------------------------------------------
    def browse_locations(self, projects: Any = None) -> dict[str, Any]:
        """Sidebar for the workspace's own file dialog."""
        try:
            from freeda_app.runtime import attachments

            rows = [{"name": "Freeda", "path": str(Path(__file__).resolve().parent)}]
            for item in projects if isinstance(projects, list) else []:
                if isinstance(item, dict) and item.get("path"):
                    rows.append({"name": str(item.get("name") or ""), "path": str(item["path"])})
            return {"ok": True, **attachments.locations(rows)}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def browse_dir(self, path: str = "", show_hidden: bool = False) -> dict[str, Any]:
        try:
            from freeda_app.runtime import attachments

            if str(path or "") == ":recent":
                return {"ok": True, **attachments.recent()}
            return {"ok": True, **attachments.list_dir(str(path or ""), bool(show_hidden))}
        except (FileNotFoundError, NotADirectoryError) as exc:
            return {"ok": False, "error": str(exc)}
        except PermissionError:
            return {"ok": False, "error": "Freeda isn't allowed to read this folder. "
                                          "Grant access in System Settings › Privacy & Security."}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def file_thumbnail(self, path: str) -> dict[str, Any]:
        try:
            from freeda_app.runtime import attachments

            return {"ok": True, **attachments.thumbnail(str(path or ""))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def file_text_preview(self, path: str) -> dict[str, Any]:
        try:
            from freeda_app.runtime import attachments

            return {"ok": True, **attachments.text_preview(str(path or ""))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def choose_files(self, paths: Any) -> dict[str, Any]:
        """The dialog's picks, described like native-picker results."""
        from freeda_app.runtime import attachments

        files, errors = [], []
        for path in paths if isinstance(paths, list) else []:
            try:
                files.append(attachments.describe(str(path)))
            except Exception as exc:
                errors.append(str(exc))
        attachments.remember(f["path"] for f in files)
        return {"ok": True, "files": files, "errors": errors}

    def reveal_path(self, path: str) -> bool:
        """Show a file in Finder (or open its folder elsewhere)."""
        target = Path(str(path or "")).expanduser()
        if not target.exists():
            return False
        try:
            if os.uname().sysname == "Darwin":
                subprocess.Popen(["open", "-R", str(target)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            else:
                folder = target if target.is_dir() else target.parent
                subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    def stage_attachment(self, name: str, data: str, mime: str = "") -> dict[str, Any]:
        """Save a pasted or dropped file so it has a path the model can open."""
        try:
            from freeda_app.runtime import attachments

            return {"ok": True, "file": attachments.stage(str(name or ""), str(data or ""),
                                                          str(mime or ""))}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def attachment_preview(self, path: str) -> dict[str, Any]:
        try:
            from freeda_app.runtime import attachments

            return {"ok": True, **attachments.preview(str(path or ""))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def project_attachment(self, session_id: str, message_id: str, index: int) -> dict[str, Any]:
        """Thumbnail data for a file part stored in an OpenCode session."""
        try:
            return {"ok": True, **self._opencode_projects.attachment(session_id, message_id,
                                                                     int(index))}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def open_attachment(self, path: str) -> bool:
        """Open an attached file with its default app."""
        p = Path(str(path or "")).expanduser()
        if not p.is_file():
            self._log(f"attachment missing: {p}")
            return False
        opener = ["open"] if os.uname().sysname == "Darwin" else ["xdg-open"]
        try:
            subprocess.Popen([*opener, str(p)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return True
        except Exception as exc:
            self._log(f"could not open {p.name}: {exc}")
            return False

    # -- live transcript (SSE) --------------------------------------------
    def watch_project_session(self, session_id: str) -> bool:
        """Tail ``/api/event`` and stream updates for one open session."""
        session_id = str(session_id or "").strip()
        if not session_id or session_id.startswith(self._CONV_PREFIX):
            return False
        with self._live_lock:
            if self._live_stop is not None:
                self._live_stop.set()
            stop = threading.Event()
            self._live_stop = stop
            self._live_session = session_id
            self._live_text = {}
            self._live_reason = {}
            self._live_closed = set()
            self._live_models = {}
            self._live_compact = ""
            self._live_last_error = ""
            self._live_flush.clear()
            self._live_turn_id = ""
            self._live_turn_session = ""
            self._live_turn_tools = {}
        threading.Thread(target=self._live_reader, args=(session_id, stop),
                         daemon=True).start()
        threading.Thread(target=self._live_flusher, args=(stop,),
                         daemon=True).start()
        self._log(f"live: watching {session_id}")
        return True

    def unwatch_project_session(self) -> bool:
        """Stop tailing the OpenCode event stream."""
        with self._live_lock:
            stop = self._live_stop
            if stop is None:
                return False
            stop.set()
            self._live_stop = None
            self._live_session = ""
            self._live_text = {}
            self._live_reason = {}
            published = self._live_turn_id
            self._live_turn_id = ""
            self._live_turn_session = ""
            self._live_turn_tools = {}
        if published:
            self._live_turn_finish("stopped")
        return True

    def watch_code_compactions(self, session_id: str, conv: str) -> bool:
        """Persist and display compaction summaries for the active Code turn."""
        session_id, conv = str(session_id or "").strip(), str(conv or "").strip()
        if not session_id or not conv:
            return False
        with self._compaction_watch_lock:
            if (session_id == self._compaction_watch_session
                    and self._compaction_watch_stop is not None
                    and not self._compaction_watch_stop.is_set()):
                return True
            if self._compaction_watch_stop is not None:
                self._compaction_watch_stop.set()
            stop = threading.Event()
            self._compaction_watch_stop = stop
            self._compaction_watch_session = session_id

        def receive(event: dict[str, Any]) -> None:
            if stop.is_set():
                return
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if str(data.get("sessionID") or "") != session_id:
                return
            kind = str(event.get("type") or "")
            def emit_live(phase: str, **payload: Any) -> None:
                with self._lock:
                    active = self._active and not self._stop
                if active:
                    self._emit("compaction", {"phase": phase, **payload})

            if kind == "session.compaction.started":
                emit_live("start", reason=str(data.get("reason") or ""))
            elif kind == "session.compaction.delta":
                delta = str(data.get("text") or "")
                if delta:
                    emit_live("delta", delta=delta)
            elif kind == "session.compaction.ended":
                summary = str(data.get("text") or data.get("summary") or "").strip()
                if summary:
                    from freeda_app.runtime import code_backend
                    code_backend.append_turn(conv, "opencode", "compaction", summary,
                                             model=_oc_model_label(data.get("model")))
                emit_live("end", item=_oc_compaction_item(data, data.get("text")))
            elif kind == "session.compaction.failed":
                error = _oc_error_text(data.get("error") or "Context compaction failed")
                if error:
                    from freeda_app.runtime import code_backend
                    code_backend.append_turn(conv, "opencode", "compaction_error", error)
                item = _oc_error_item(data.get("error") or "Context compaction failed")
                if item.get("kind") == "error":
                    item["title"] = "Context compaction failed"
                emit_live("failed", item=item)

        def run() -> None:
            try:
                self._opencode_projects.stream_events(stop, receive)
            except Exception as exc:  # pragma: no cover - defensive
                if not stop.is_set():
                    print(f"[workspace] compaction watch failed: {exc}", flush=True)

        threading.Thread(target=run, daemon=True).start()
        return True

    def stop_compaction_watch(self) -> bool:
        with self._compaction_watch_lock:
            stop = self._compaction_watch_stop
            self._compaction_watch_stop = None
            self._compaction_watch_session = ""
        if stop is None:
            return False
        stop.set()
        return True

    def _live_reader(self, session_id: str, stop: threading.Event) -> None:
        def handle(event: dict[str, Any]) -> None:
            if stop.is_set():
                return
            try:
                self._live_event(session_id, event)
            except Exception as exc:  # pragma: no cover - defensive
                print(f"[workspace] live event failed: {exc}", flush=True)

        def state(up: bool, detail: str) -> None:
            if not stop.is_set():
                self._live_call("liveConn", {"up": up, "detail": detail})
                if not up:
                    self._log(f"live: lost OpenCode event stream ({detail}); reconnecting")
                else:
                    self._log("live: reconnected to OpenCode")

        try:
            self._opencode_projects.stream_events(stop, handle, state)
        except Exception as exc:  # pragma: no cover - defensive
            if not stop.is_set():
                print(f"[workspace] live stream stopped: {exc}", flush=True)

    @staticmethod
    def _part_key(prefix: str, data: dict[str, Any]) -> str:
        # OpenCode keys a part by (message id, ordinal). One text and one
        # reasoning part per message is the norm, but carrying the ordinal
        # keeps the correlation correct if that ever changes.
        ordinal = data.get("ordinal")
        try:
            ordinal = int(ordinal)
        except (TypeError, ValueError):
            ordinal = 0
        return f"{prefix}:{data.get('assistantMessageID') or ''}:{ordinal}"

    @staticmethod
    def _error_text(value: Any) -> str:
        return _oc_error_text(value)

    @classmethod
    def _tool_output(cls, data: dict[str, Any]) -> str:
        content = data.get("content")
        if isinstance(content, list):
            chunks = [
                str(c.get("text"))
                for c in content
                if isinstance(c, dict) and isinstance(c.get("text"), str)
            ]
            return "\n".join(chunks)
        return ""

    def _status_label(self, model_id: str, data: dict[str, Any]) -> str:
        finish = str(data.get("finish") or "").strip()
        if finish.lower() in {"success", "succeeded", "completed"}:
            finish = ""
        bits = [b for b in (model_id, finish) if b]
        tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
        try:
            out = int(tokens.get("output") or 0)
            if out:
                bits.append(f"{out} tok")
        except (TypeError, ValueError):
            pass
        return " · ".join(bits)

    def _live_event(self, session_id: str, event: dict[str, Any]) -> None:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if str(data.get("sessionID") or "") != session_id:
            return
        kind = str(event.get("type") or "")
        if kind == "session.step.started":
            message_id = str(data.get("assistantMessageID") or "")
            model = data.get("model")
            model_id = model.get("id") if isinstance(model, dict) else ""
            with self._live_lock:
                if message_id and model_id:
                    self._live_models[message_id] = model_id
                self._live_last_error = ""
            self._live_call("liveStep", {"messageID": message_id})
            if _oc_model(model):
                self._live_call("liveModel", {"last": _oc_model(model),
                                              "agent": str(data.get("agent") or "")})
        elif kind == "session.execution.started":
            with self._live_lock:
                self._live_last_error = ""
            self._live_call("liveStep", {})
        elif kind == "session.model.selected":
            model = _oc_model(data.get("model"))
            if model:
                self._live_call("liveModel", {"selected": model})
                prev = _oc_model_label(data.get("previous"))
                label = _oc_model_label(data.get("model"))
                if label != prev:
                    self._live_call("liveItem", {"kind": "notice", "tone": "info", "icon": "cpu",
                                                 "label": f"Model → {label}",
                                                 "detail": f"was {prev}" if prev else ""})
        elif kind == "session.agent.selected":
            agent = str(data.get("agent") or "")
            if agent and agent != str(data.get("previous") or ""):
                self._live_call("liveModel", {"agent": agent})
                self._live_call("liveItem", {"kind": "notice", "tone": "info", "icon": "bot",
                                             "label": f"Agent → {agent}", "detail": ""})
        elif kind == "session.compaction.started":
            self._live_call("liveCompaction", {"phase": "start",
                                               "reason": str(data.get("reason") or "")})
        elif kind == "session.compaction.delta":
            delta = str(data.get("text") or "")
            if delta:
                with self._live_lock:
                    self._live_compact += delta
                self._live_flush.set()
        elif kind == "session.compaction.ended":
            with self._live_lock:
                self._live_compact = ""
            self._live_call("liveCompaction", {"phase": "end",
                                               "item": _oc_compaction_item(data, data.get("text"))})
        elif kind == "session.compaction.failed":
            with self._live_lock:
                self._live_compact = ""
            item = _oc_error_item(data.get("error") or "Context compaction failed")
            if item["kind"] == "error":
                item["title"] = "Context compaction failed"
            self._live_call("liveCompaction", {"phase": "failed", "item": item})
        elif kind == "session.retry.scheduled":
            try:
                attempt = int(data.get("attempt") or 0)
            except (TypeError, ValueError):
                attempt = 0
            wait = 0.0
            try:
                wait = max(0.0, (float(data.get("at") or 0) / 1000.0) - time.time())
            except (TypeError, ValueError):
                pass
            self._live_call("liveRetry", {
                "attempt": attempt,
                "wait": round(wait),
                "message": _oc_error_text(data.get("error")),
            })
        elif kind == "session.status":
            status = data.get("status") if isinstance(data.get("status"), dict) else {}
            if str(status.get("type") or "") == "retry":
                self._live_call("liveRetry", {
                    "attempt": status.get("attempt") or 0,
                    "wait": 0,
                    "message": _oc_error_text(status.get("message")),
                })
        elif kind == "session.synthetic":
            notice = _oc_synthetic_notice(data.get("text"))
            if notice:
                self._live_call("liveItem", notice)
        elif kind == "session.text.started":
            self._live_call("liveTextStart", {"key": self._part_key("text", data)})
        elif kind == "session.text.delta":
            self._queue_delta(self._part_key("text", data),
                              str(data.get("delta") or ""), False)
        elif kind == "session.text.ended":
            self._close_part(self._part_key("text", data),
                             str(data.get("text") or ""), False)
        elif kind == "session.reasoning.started":
            self._live_call("liveReasonStart", {"key": self._part_key("reason", data)})
        elif kind == "session.reasoning.delta":
            self._queue_delta(self._part_key("reason", data),
                              str(data.get("delta") or ""), True)
        elif kind == "session.reasoning.ended":
            self._close_part(self._part_key("reason", data),
                             str(data.get("text") or ""), True)
        elif kind == "session.tool.input.started":
            # The tool's name arrives here; the parsed arguments arrive on
            # ``session.tool.called`` a moment later.
            self._live_call("liveToolStart", {
                "id": str(data.get("id") or ""),
                "name": str(data.get("name") or "tool"),
                "args": {},
            })
        elif kind == "session.tool.called":
            self._live_call("liveToolArgs", {
                "id": str(data.get("id") or ""),
                "args": data.get("input") if isinstance(data.get("input"), dict) else {},
            })
        elif kind == "session.tool.success":
            self._live_call("liveToolEnd", {
                "id": str(data.get("id") or ""),
                "result": self._tool_output(data),
                "error": False,
            })
        elif kind == "session.tool.failed":
            self._live_call("liveToolEnd", {
                "id": str(data.get("id") or ""),
                "result": self._error_text(data.get("error")) or self._tool_output(data),
                "error": True,
            })
        elif kind == "session.step.ended":
            message_id = str(data.get("assistantMessageID") or "")
            with self._live_lock:
                model_id = self._live_models.get(message_id, "")
            label = self._status_label(model_id, data)
            if label:
                self._live_call("liveStatus", {"label": label})
            if isinstance(data.get("tokens"), dict):
                threading.Thread(target=self._live_gauge,
                                 args=(session_id, model_id, data["tokens"]),
                                 daemon=True).start()
        elif kind in ("session.step.failed", "session.execution.failed"):
            self._live_error(_oc_error_item(data.get("error") or "The run failed"))
            if kind == "session.execution.failed":
                self._live_call("liveIdle", {})
        elif kind == "session.execution.interrupted":
            reason = str(data.get("reason") or "")
            self._live_error({"kind": "notice", "tone": "warn", "icon": "circle-stop",
                              "label": "Interrupted", "detail": reason})
            self._live_call("liveIdle", {})
        elif kind in ("session.idle", "session.execution.succeeded"):
            self._live_call("liveIdle", {})
        self._live_publish(session_id, kind, data)

    def _live_gauge(self, session_id: str, model_id: str, tokens: dict[str, Any]) -> None:
        """Refresh the Context window from a finished OpenCode step."""
        try:
            from freeda_app.runtime import usage_metrics

            info = usage_metrics.opencode_context({"id": model_id}, tokens)
            past = usage_metrics.session_context("opencode", session_id) or {}
            if past.get("session"):
                info["session"] = past["session"]
        except Exception as exc:
            print(f"[workspace] usage gauge: {exc}", flush=True)
            return
        with self._live_lock:
            if self._live_session != session_id:
                return
        self._live_call("setContext", info)
        self._live_call("usageChanged", {})

    def _live_error(self, item: dict[str, Any]) -> None:
        """Show an error/notice once, even when a step and its run both fail."""
        key = f"{item.get('kind')}:{item.get('message') or item.get('label')}"
        with self._live_lock:
            if key == self._live_last_error:
                return
            self._live_last_error = key
        self._live_call("liveItem", item)

    # -- live journal publishing (Phase 2) --------------------------------
    # A native OpenCode session this window is merely *watching* (not one of
    # Freeda's own turns, which assistant.ask already journals) is mirrored into
    # the same session journal, so the phone can follow it too. Every step is
    # best-effort: a journal failure must never disturb the live view.
    def _live_session_for(self, session_id: str) -> str:
        try:
            from freeda_app.runtime import code_backend

            return code_backend.conversation_for("opencode", session_id) or str(session_id or "")
        except Exception:
            return str(session_id or "")

    def _live_prompt_for_session(self, session_id: str) -> str:
        """Read the newest user prompt for a watched native OpenCode turn."""
        try:
            entry = self._opencode_projects._transcript_entry(session_id, refresh=True)
            for message in reversed(entry.get("messages") or []):
                if not isinstance(message, dict) or str(message.get("type") or "").lower() != "user":
                    continue
                text = message.get("text")
                if not isinstance(text, str) or not text.strip():
                    meta = message.get("metadata")
                    text = meta.get("displayText") if isinstance(meta, dict) else ""
                return str(text or "").strip()
        except Exception as exc:  # noqa: BLE001 - journaling must not disrupt the live view
            print(f"[workspace] could not capture watched turn prompt: {exc}", flush=True)
        return ""

    def _live_turn_start(self, session_id: str) -> None:
        with self._live_lock:
            if self._live_turn_id:
                return
            session = self._live_session_for(session_id)
            self._live_turn_session = session
        prompt = self._live_prompt_for_session(session_id)
        try:
            from freeda_app.runtime import live_turn

            turn_id = live_turn.begin(prompt, "desktop", "code", session=session)
        except Exception:
            turn_id = None
        with self._live_lock:
            if turn_id:
                self._live_turn_id = turn_id

    def _live_turn_push(self, name: str, payload: dict[str, Any]) -> None:
        with self._live_lock:
            turn_id = self._live_turn_id
        if not turn_id:
            return
        try:
            from freeda_app.runtime import live_turn

            if live_turn.stop_requested(turn_id):
                self._live_abort_local()
            live_turn.event(turn_id, name, payload)
        except Exception:
            pass

    def _live_turn_finish(self, status: str = "complete", reply: str = "",
                          error: str = "", note: str = "") -> None:
        with self._live_lock:
            turn_id = self._live_turn_id
            self._live_turn_id = ""
            self._live_turn_tools = {}
        if not turn_id:
            return
        try:
            from freeda_app.runtime import live_turn

            live_turn.finish(turn_id, status, reply=reply, error=error, note=note)
        except Exception:
            pass

    def _live_turn_busy(self) -> bool:
        """True while this window still has a turn in flight."""
        with self._lock:
            if self._active:
                return True
        with self._live_lock:
            return bool(self._live_turn_id)

    @staticmethod
    def _assistant_busy() -> bool:
        """True while any in-process assistant turn (including an orb turn) runs.

        ``assistant`` owns one busy flag for the process; the orb and any other
        in-process surface use it without touching this window's ``_active``.
        A restart that only waited on ``_active`` could cut one of those turns.
        """
        try:
            from freeda_app.runtime import assistant

            return bool(getattr(assistant.Z, "b", False))
        except Exception:  # noqa: BLE001 - a missing assistant is not busy
            return False

    def _restart_busy(self) -> bool:
        return self._live_turn_busy() or self._assistant_busy()

    def finish_live_turns_for_restart(self) -> None:
        """Wait for the running turn, then close any that remain, before re-exec.

        A restart that cuts a turn mid-stream loses it: the reply is never
        written to the conversation log and the window comes back with the run's
        reasoning, tools and events gone (they lived only in the streamed DOM), so
        the turn reads as if it never happened. Wait for the turn to finish and be
        recorded first; a truly stuck turn is only waited out for
        ``RESTART_MAX_WAIT`` seconds, then closed as ``stopped`` so the fresh
        window still starts clean. ``live_turn`` also reconciles any turn whose
        driver has already gone.
        """
        deadline = time.monotonic() + RESTART_MAX_WAIT if RESTART_MAX_WAIT > 0 else None
        waited = 0.0
        while self._restart_busy() and (deadline is None or time.monotonic() < deadline):
            time.sleep(_RESTART_POLL)
            waited += _RESTART_POLL
            if waited % 30 < _RESTART_POLL:
                self._log(f"restart waiting: a turn has been active for {waited:.0f}s")
        if self._restart_busy():
            # The cap elapsed with work still running. Closing the turn journal
            # is not the same as stopping the work, so ask this window's own
            # turn to stop first, then give its backend a bounded interval to
            # tear down the process tree before re-exec (incident 009).
            self._log("restart deadline: stopping the active turn before restart")
            self._live_abort_local()
            cleanup_deadline = time.monotonic() + _RESTART_CLEANUP_WAIT
            while self._restart_busy() and time.monotonic() < cleanup_deadline:
                time.sleep(_RESTART_POLL)
            if self._restart_busy():
                self._log("restart proceeding with a turn still active after cleanup wait")
        note = "the workspace restarted"
        self._live_turn_finish("stopped", note=note)
        try:
            from freeda_app.runtime import live_turn

            live_turn.finish_all_local("stopped", note=note)
        except Exception:
            pass

    def _live_abort_local(self) -> None:
        """Stop this window's own turn when the journal asks for it."""
        try:
            client = self._client()
        except Exception:
            client = None
        abort = getattr(client, "abort", None)
        if callable(abort):
            threading.Thread(target=abort, daemon=True).start()

    def _live_publish(self, session_id: str, kind: str, data: dict[str, Any]) -> None:
        """Map an OpenCode stream event to a live_turn journal mutation."""
        try:
            with self._lock:
                if self._active:
                    return  # Freeda's own turn: assistant.ask already journals it
            content = kind in (
                "session.text.delta", "session.reasoning.delta",
                "session.tool.input.started", "session.tool.called",
                "session.tool.success", "session.tool.failed", "session.synthetic",
            )
            # A turn opens on its own start signal, or on the first content event
            # if the start did not reach us (a session already mid-run).
            if content or kind in ("session.execution.started", "session.step.started"):
                self._live_turn_start(session_id)
            if kind == "session.text.delta":
                delta = str(data.get("delta") or "")
                if delta:
                    self._live_turn_push("text", {"text": delta})
            elif kind == "session.reasoning.delta":
                delta = str(data.get("delta") or "")
                if delta:
                    self._live_turn_push("reasoning", {"text": delta})
            elif kind == "session.tool.input.started":
                tool_id = str(data.get("id") or "")
                if tool_id:
                    with self._live_lock:
                        self._live_turn_tools[tool_id] = str(data.get("name") or "tool")
            elif kind == "session.tool.called":
                tool_id = str(data.get("id") or "")
                with self._live_lock:
                    name = self._live_turn_tools.get(tool_id, "tool")
                args = data.get("input") if isinstance(data.get("input"), dict) else {}
                self._live_turn_push("tool_start", {"name": name, "args": args})
            elif kind in ("session.tool.success", "session.tool.failed"):
                tool_id = str(data.get("id") or "")
                with self._live_lock:
                    name = self._live_turn_tools.pop(tool_id, "tool")
                failed = kind == "session.tool.failed"
                result = (self._error_text(data.get("error")) or self._tool_output(data)) \
                    if failed else self._tool_output(data)
                self._live_turn_push("tool_end",
                                     {"name": name, "result": result, "error": failed})
            elif kind == "session.synthetic":
                notice = _oc_synthetic_notice(data.get("text"))
                if notice:
                    self._live_turn_push("notice", {"label": notice.get("label") or "",
                                                    "detail": notice.get("detail") or ""})
            elif kind in ("session.model.selected", "session.agent.selected"):
                # A model/agent switch reads as a notice in the fold.
                pass
            elif kind in ("session.step.failed", "session.execution.failed"):
                error = self._error_text(data.get("error")) or "The run failed"
                self._live_turn_push("error", {"error": error})
                if kind == "session.execution.failed":
                    self._live_turn_finish("error", error=error)
            elif kind == "session.execution.interrupted":
                self._live_turn_finish("stopped")
            elif kind in ("session.idle", "session.execution.succeeded"):
                self._live_turn_finish("complete")
        except Exception:
            pass

    def _queue_delta(self, key: str, delta: str, is_reason: bool) -> None:
        if not delta:
            return
        with self._live_lock:
            if key in self._live_closed:
                return
            buffer = self._live_reason if is_reason else self._live_text
            buffer[key] = buffer.get(key, "") + delta
        self._live_flush.set()

    def _close_part(self, key: str, text: str, is_reason: bool) -> None:
        with self._live_lock:
            self._live_closed.add(key)
            (self._live_reason if is_reason else self._live_text).pop(key, None)
        method = "liveReasonEnd" if is_reason else "liveTextEnd"
        self._live_call(method, {"key": key, "text": text})

    def _live_flusher(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self._live_flush.wait(0.08)
            self._live_flush.clear()
            with self._live_lock:
                text, self._live_text = self._live_text, {}
                reason, self._live_reason = self._live_reason, {}
                compact, self._live_compact = self._live_compact, ""
                closed = set(self._live_closed)
            if compact:
                self._live_call("liveCompaction", {"phase": "delta", "delta": compact})
            for key, delta in text.items():
                if key not in closed:
                    self._live_call("liveTextDelta", {"key": key, "delta": delta})
            for key, delta in reason.items():
                if key not in closed:
                    self._live_call("liveReasonDelta", {"key": key, "delta": delta})

    def _live_call(self, method: str, payload: dict[str, Any]) -> None:
        win = self._window
        if win is None:
            return
        try:
            win.evaluate_js(
                f"window.FreedaBridge && FreedaBridge.{method} && "
                f"FreedaBridge.{method}({json.dumps(payload or {}, default=str)})"
            )
        except Exception:
            pass

    def _client(self) -> Any:
        try:
            from freeda_app.runtime import assistant

            return getattr(assistant.Z, "c", None)
        except Exception:
            return None

    def list_sessions(self) -> list[dict[str, Any]]:
        """Sidebar rows: every stored transcript, newest first."""
        try:
            from freeda_app.runtime import freeda_sessions as sessions

            rows = sessions.list_sessions()
        except Exception as exc:
            print(f"[workspace] list sessions failed: {exc}", flush=True)
            return []
        active = ""
        client = self._client()
        if client is not None:
            try:
                active = Path(client.active_session_path()).name
            except Exception:
                active = ""
        for row in rows:
            row["active"] = bool(active) and row["name"] == active
        return rows

    def delete_session(self, name: str) -> dict[str, Any]:
        """Delete a saved Freeda transcript without disrupting a live turn."""
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working; try again when the turn finishes."}
        try:
            from freeda_app.runtime import freeda_sessions as sessions

            raw_name = str(name or "")
            if Path(raw_name).name != raw_name:
                return {"ok": False, "error": "Invalid session name."}
            path = sessions.session_path(raw_name)
            if not path.is_file():
                return {"ok": False, "error": "That chat session no longer exists."}

            client = self._client()
            if client is not None:
                active_path = str(client.active_session_path() or "")
                if active_path:
                    try:
                        is_active = Path(active_path).resolve() == path.resolve()
                    except OSError:
                        is_active = Path(active_path).absolute() == path.absolute()
                    if is_active and not client.forget_session_file(path):
                        return {
                            "ok": False,
                            "error": "This is Freeda's active chat. Start a new session before deleting it.",
                        }
                client.discard_session_cache(path)

            if not sessions.delete_session(raw_name):
                return {"ok": False, "error": "That chat session no longer exists."}
            return {"ok": True}
        except Exception as exc:
            message = f"Could not delete chat session: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message}

    @staticmethod
    def _restore_failed_chat_activity(data: dict[str, Any]) -> dict[str, Any]:
        """Rebuild missing failed-turn activity from its durable live journal."""
        session = str(data.get("id") or "")
        items = data.get("items")
        if not session or not isinstance(items, list):
            return data
        try:
            from freeda_app.runtime import live_turn

            snapshots = live_turn.session_history(None, session)
        except Exception:  # noqa: BLE001 - history remains readable without the journal
            return data
        by_prompt: dict[str, list[dict[str, Any]]] = {}

        def prompt_key(value: Any) -> str:
            text = str(value or "")
            try:
                from freeda_core import inject
                text = inject.request(text)
            except Exception:
                pass
            try:
                from freeda_app.runtime import attachments
                text, _files = attachments.split(text)
            except Exception:
                pass
            return " ".join(text.split()).casefold()

        for snapshot in snapshots:
            key = prompt_key(snapshot.get("prompt"))
            if key:
                by_prompt.setdefault(key, []).append(snapshot)
        rebuilt: list[dict[str, Any]] = []
        index = 0
        while index < len(items):
            user = items[index]
            rebuilt.append(user)
            if user.get("kind") != "user":
                index += 1
                continue
            key = prompt_key(user.get("text"))
            matches = by_prompt.get(key) or []
            end = next((pos for pos in range(index + 1, len(items))
                        if items[pos].get("kind") == "user"), len(items))
            if matches:
                snapshot = matches.pop(0)
                status = str(snapshot.get("status") or "active")
                if status in {"error", "stopped"}:
                    for block in snapshot.get("blocks") or []:
                        if not isinstance(block, dict):
                            continue
                        kind = str(block.get("kind") or "")
                        text = str(block.get("text") or "")
                        if kind == "reasoning" and text.strip():
                            rebuilt.append({"kind": "reasoning", "text": text})
                        elif kind == "text" and text.strip():
                            rebuilt.append({"kind": "narration", "text": text, "label": "Narration"})
                        elif kind == "tool":
                            rebuilt.append({"kind": "tool", "id": str(block.get("id") or ""),
                                            "name": str(block.get("name") or "tool"),
                                            "args": block.get("args") or {},
                                            "result": str(block.get("result") or ""),
                                            "error": bool(block.get("error"))})
                        elif kind:
                            rebuilt.append({"kind": "event", "label": str(block.get("name") or kind),
                                            "detail": text})
                    rebuilt.append({"kind": "error", "message": str(snapshot.get("error") or
                                                                      f"The turn was {status}.")})
                    index = end
                    continue
            rebuilt.extend(items[index + 1:end])
            index = end
        data["items"] = rebuilt
        return data

    def open_session(self, name: str, cursor: int = 0) -> dict[str, Any]:
        """Load a transcript for display and continue it on the next turn."""
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working."}
        try:
            from freeda_app.runtime import freeda_sessions as sessions
        except Exception as exc:  # pragma: no cover - defensive
            return {"ok": False, "error": str(exc)}
        try:
            data = sessions.open_session(name, cursor=cursor)
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        data = self._restore_failed_chat_activity(data)
        # Remember which chat transcript is now live, so a later mode change can
        # name it in the confirmation card (the chat-session anchor).
        self._chat_title = str(data.get("title") or name or "")
        client = self._client()
        if client is not None:
            try:
                info = client.resume_session(sessions.session_path(name))
                dropped = int(info.get("dropped") or 0) if isinstance(info, dict) else 0
                if dropped:
                    data["warning"] = (
                        f"resumed with the last {info.get('kept')} messages in context "
                        f"({dropped} older messages stay on disk)"
                    )
            except Exception as exc:
                data["warning"] = str(exc)
        measured = _usage_context("freeda", str(data.get("id") or ""))
        if measured:
            if isinstance(data.get("context"), dict) and data["context"].get("tps"):
                measured.setdefault("tps", data["context"]["tps"])
            data["context"] = measured
        self._log(f"session: {data.get('title') or name}")
        return {"ok": True, **data}

    def rename_session(self, name: str, title: str) -> bool:
        try:
            from freeda_app.runtime import freeda_sessions as sessions

            return sessions.rename(name, title)
        except Exception as exc:
            print(f"[workspace] rename session failed: {exc}", flush=True)
            return False

    # -- IDE overlay -------------------------------------------------------
    # The IDE page (ide.PAGE) runs in an iframe above the workspace and calls
    # ide_call(); its terminal output and chat stream come back as "ide" events.
    _IDE_METHODS = frozenset({
        "info", "list_files", "read", "write", "run", "new_file", "set_root", "ui_get", "ui_set",
        "chat", "chat_stop", "chat_new", "chat_backends",
        "term_create", "term_write", "term_resize", "term_kill",
        # git panel (gitkit.GitApiMixin): read-only views, stage/commit/switch/fetch, AI helpers
        "git_status", "git_log", "git_branches", "git_worktrees", "git_show", "git_diff",
        "git_stage", "git_unstage", "git_commit", "git_switch", "git_fetch", "git_ai",
    })

    def _ide_api(self) -> Any:
        if self._ide is None:
            from freeda_app.surfaces import ide

            self._ide = ide.Api(push=lambda kind, payload: self._emit(
                "ide", {"kind": kind, "payload": payload}))
        return self._ide

    def _close_ide(self) -> None:
        ide_api, self._ide = self._ide, None
        if ide_api is not None:
            try:
                ide_api.chat_stop()
                ide_api.close_terminals()
            except Exception:
                pass

    def ide_open(self, path: str, session: str = "") -> dict[str, Any]:
        """Point the IDE at a project folder (and optionally an OpenCode session)."""
        try:
            result = self._ide_api().set_root(str(path or ""), str(session or ""))
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if result.get("ok"):
            self._log(f"IDE: {result.get('path')}")
        return result

    def ide_call(self, name: str, args: Optional[list] = None) -> Any:
        name = str(name or "")
        if name not in self._IDE_METHODS:
            return {"ok": False, "error": f"unknown IDE call: {name}"}
        try:
            return getattr(self._ide_api(), name)(*(args or []))
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _live_view_session(self) -> str:
        """The journal session this window is showing, or ``""`` for the legacy doc.

        A turn is published under the session the next turn would join
        (:func:`live_turn.session_for`): the resumed chat transcript, else the
        open project conversation, else the code folder's conversation. Reading
        with the same key is what keeps the desktop from adopting a turn running
        in another chat.
        """
        client = self._client()
        if self._chat_session_resumed():
            try:
                path = client.active_session_path() if client is not None else ""
            except Exception:  # noqa: BLE001
                path = ""
            return Path(str(path)).stem if path else ""
        if self._open_conv:
            return str(self._open_conv)
        if str(getattr(self, "_mode", "") or "") == "code":
            try:
                from freeda_app.runtime import code_backend

                return str(code_backend.conversation())
            except Exception:  # noqa: BLE001
                return ""
        try:
            path = client.active_session_path() if client is not None else ""
        except Exception:  # noqa: BLE001
            path = ""
        return Path(str(path)).stem if path else ""

    def live_turn_snapshot(self, session: str = "") -> dict[str, Any]:
        """Read the live turn for ``session`` (else the one this window shows).

        With a session this folds that session's journal instead of the legacy
        per-principal document, so a turn in another conversation is neither
        lost nor mistaken for this window's.
        """
        try:
            from freeda_app.runtime import live_turn

            session = str(session or "") or self._live_view_session()
            return live_turn.snapshot(None, session or None)
        except Exception as exc:
            return {"status": "idle", "events": [],
                    "error": f"{type(exc).__name__}: {exc}"}

    def turn_recovery_html(self, turn_id: str = "") -> dict[str, Any]:
        """Render the Extra actions block for this session's failed turn.

        The planned actions render at once, with Continue and Retry disabled by
        the component because ``cleanup`` starts as ``unknown``. A status check
        is what later enables them.
        """
        try:
            from freeda_app.runtime import turn_recovery

            if not turn_recovery.enabled():
                return {"html": ""}
            from freeda_app.runtime import live_turn
            from freeda_app.runtime.turn_recovery_component import render_extra_actions

            snapshot = live_turn.snapshot(None, self._live_view_session() or None)
            expected = str(turn_id or "")
            if expected and str(snapshot.get("id") or "") != expected:
                return {"html": ""}
            if snapshot.get("status") != "error" or not snapshot.get("error"):
                return {"html": ""}
            recovery = snapshot.get("recovery")
            if not isinstance(recovery, dict):
                recovery = turn_recovery.classify_failure(
                    snapshot.get("error"), str(snapshot.get("mode") or "chat"))
            recovery = {
                **recovery,
                "actions": turn_recovery.planned_actions(str(recovery.get("category") or "")),
                "turn_id": str(snapshot.get("id") or ""),
            }
            return {"html": render_extra_actions(recovery)}
        except Exception:
            return {"html": ""}

    def _turn_running(self) -> bool:
        """Whether a turn is running in this window right now."""
        with self._lock:
            if getattr(self, "_active", False):
                return True
        try:
            from freeda_app.runtime import assistant

            return bool(getattr(assistant.Z, "b", False))
        except Exception:  # noqa: BLE001 - a missing client cannot be busy
            return False

    @staticmethod
    def _continue_prompt(snapshot: Optional[dict[str, Any]] = None) -> str:
        """Build a compact handover for a user-approved continuation.

        The live journal keeps the original request, visible partial response,
        and a structured activity timeline. Use those as handover material, but
        never include hidden reasoning or raw tool arguments/results. A timeout
        can happen after a remote provider accepted the request, so the next
        turn is explicitly asked to inspect current state before repeating any
        side effect.
        """
        snap = snapshot if isinstance(snapshot, dict) else {}
        original = " ".join(str(snap.get("prompt") or "").split())
        if len(original) > 12_000:
            original = original[:8_000] + "\n[Middle of the original request omitted]\n" + original[-4_000:]
        partial = str(snap.get("text") or "").strip()[-6_000:]
        blocks = snap.get("blocks") if isinstance(snap.get("blocks"), list) else []
        activity: list[str] = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            kind = str(block.get("kind") or "")
            if kind == "tool":
                name = " ".join(str(block.get("name") or "tool").split())[:80]
                state = "failed" if block.get("error") else "ran"
                item = f"{name} ({state})"
            elif kind == "event":
                item = " ".join(str(block.get("name") or "event").split())[:80]
            else:
                continue
            if item and item not in activity:
                activity.append(item)
        activity_text = "; ".join(activity[-20:])
        recovery = snap.get("recovery") if isinstance(snap.get("recovery"), dict) else {}
        category = str(recovery.get("category") or "").replace("_", " ")
        timeout_note = (
            "The previous request may have completed remotely even though its "
            "response timed out. Verify the current state before repeating work.\n\n"
            if category == "timeout" else ""
        )
        handover = [
            "Continue the interrupted turn from the saved conversation and current workspace state.",
            timeout_note.rstrip(),
            "First inspect what actually completed. Treat the saved timeline and partial response as clues, "
            "not proof that a side effect succeeded. Do not repeat completed edits, commands, commits, "
            "messages, or other external actions. If an action's outcome is uncertain, check its current "
            "state before doing it again. Then complete the remaining parts of the original request and "
            "report what is done and anything still blocked.",
        ]
        if original:
            handover.extend(["Original user request:", original])
        if activity_text:
            handover.extend(["Recorded activity (tool names/status only):", activity_text])
        if partial:
            handover.extend(["Partial visible response (may be incomplete):", partial])
        return "\n\n".join(part for part in handover if part)

    def turn_recovery_action(self, turn_id: str, action: str) -> dict[str, Any]:
        """Refresh the turn status, or start its approved recovery action.

        ``check_status`` re-reads the journal and returns the re-rendered block,
        with Continue and Retry enabled only when the turn is finished and
        nothing is running here. ``continue``, ``retry`` and ``fresh_session``
        start a new turn only after the same validation, and only once per turn
        id. Every refusal changes nothing.
        """
        action = str(action or "").strip()
        try:
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import turn_recovery

            if not turn_recovery.enabled():
                return {"ok": False, "message": "Turn recovery is currently off."}
            if action != "check_status" and action not in turn_recovery.STARTERS:
                return {"ok": False, "message": "That action is not available."}
            from freeda_app.runtime.turn_recovery_component import render_extra_actions

            session = self._live_view_session() or ""
            stopped, snapshot = live_turn.work_stopped(None, session or None)
        except Exception:  # noqa: BLE001 - a guidance renderer never raises
            return {"ok": False, "message": "Could not read this turn's status."}
        turn_id = str(turn_id or "")
        if str(snapshot.get("id") or "") != turn_id:
            return {"ok": False, "message": "This turn is no longer the current saved turn."}
        recovery = snapshot.get("recovery")
        if not isinstance(recovery, dict):
            recovery = turn_recovery.classify_failure(
                snapshot.get("error"), str(snapshot.get("mode") or "chat"))
        recovery = {**recovery, "turn_id": turn_id}
        active = str(snapshot.get("status") or "") == "active"
        if action == "check_status":
            busy = self._turn_running()
            updated = turn_recovery.after_status(
                recovery, stopped=stopped, active=active or busy)
            message = ("Freeda is still finishing the previous turn."
                       if (active or busy)
                       else "No work is running. Continue or retry when you are ready.")
            return {"ok": True, "cleanup": updated.get("cleanup"),
                    "html": render_extra_actions(updated), "message": message}

        # Everything below starts a new turn, so re-validate the whole gate.
        if active or self._turn_running():
            return {"ok": False,
                    "message": "Freeda is still finishing the previous turn, so nothing was started."}
        if str(snapshot.get("status") or "") != "error":
            return {"ok": False, "message": "This turn is no longer in a failed state."}
        if turn_id in self._recovered:
            return {"ok": False, "message": "This turn was already recovered."}
        if session and session != (self._live_view_session() or ""):
            return {"ok": False, "message": "Open the conversation this turn belongs to first."}
        mode = str(snapshot.get("mode") or "chat").lower()
        if mode not in self._TOGGLES:
            mode = "chat"
        if action == "fresh_session":
            text = self._continue_prompt(snapshot)
            with self._lock:
                if self._active:
                    return {"ok": False,
                            "message": "Freeda is still working, so nothing was started."}
                if turn_id in self._recovered:
                    return {"ok": False, "message": "This turn was already recovered."}
                self._recovered.add(turn_id)
            self.new_session()
            self.ask(text, mode)
            return {"ok": True, "started": True, "mode": mode,
                    "message": "Continuing with a handover in a fresh session."}
        if action == "retry":
            text = str(snapshot.get("prompt") or "").strip()
            if not text:
                return {"ok": False,
                        "message": "The original request was not saved, so there is nothing to retry."}
        else:
            text = self._continue_prompt(snapshot)
        with self._lock:
            if self._active:
                return {"ok": False,
                        "message": "Freeda is still working, so nothing was started."}
            if turn_id in self._recovered:
                return {"ok": False, "message": "This turn was already recovered."}
            self._recovered.add(turn_id)
        self.ask(text, mode)
        return {"ok": True, "started": True, "mode": mode,
                "message": "Continuing this conversation."}

    def live_turn_since(self, session: str = "", seq: int = 0) -> dict[str, Any]:
        """Journal records newer than ``seq`` for a reconnecting client."""
        try:
            from freeda_app.runtime import live_turn

            session = str(session or "") or self._live_view_session()
            records = live_turn.since(None, session or None, seq)
            return {"records": records}
        except Exception as exc:
            return {"records": [], "error": f"{type(exc).__name__}: {exc}"}

    def live_turn_claim(self, turn_id: str) -> dict[str, Any]:
        """JS -> Python: this window takes over the turn's approval cards."""
        try:
            from freeda_app.runtime import live_turn

            claimed = live_turn.claim(str(turn_id or ""), "workspace",
                                      None, self._live_view_session() or None)
            return {"claimed": bool(claimed),
                    "turn": claimed or live_turn.snapshot(
                        None, self._live_view_session() or None)}
        except Exception as exc:
            return {"claimed": False, "turn": {"status": "idle", "events": []},
                    "error": f"{type(exc).__name__}: {exc}"}

    # -- Python -> JS ------------------------------------------------------
    def _js(self, code: str) -> bool:
        win = self._window
        if win is None:
            return False
        try:
            win.evaluate_js(code)
            return True
        except Exception:
            return False

    def _emit(self, kind: str, payload: Optional[dict[str, Any]] = None) -> bool:
        data = dict(payload or {})
        with self._emit_lock:
            self._emit_seq += 1
            data.setdefault("seq", self._emit_seq)
        data.setdefault("at", time.time())
        with self._lock:
            journal_turn = self._chat_journal_turn_id
        if journal_turn and kind not in {"prompt_details", "status"}:
            try:
                from freeda_app.runtime import live_turn

                live_turn.event(journal_turn, kind, data)
            except Exception:
                pass
        return self._js(
            "window.FreedaBridge && FreedaBridge.onEvent("
            f"{json.dumps(kind)}, {json.dumps(data, default=str)})"
        )

    # -- approvals ---------------------------------------------------------
    def _on_approval_request(self, payload: dict[str, Any]) -> bool:
        """Presenter for ``approvals``: raise the window, then render the card.

        Return True only if the card reached the page, so the broker falls back
        to the terminal (or a denial) instead of waiting on an unseen request.
        """
        if self._relay_approval(payload):
            return True
        if self._presenter is not None:
            try:
                self._presenter()
            except Exception:
                pass
        return self._emit("approval_request", payload)

    def _relay_approval(self, payload: dict[str, Any]) -> bool:
        """Hand a card to the phone when the turn was handed over to it."""
        try:
            from freeda_app.runtime import approvals
            from freeda_app.runtime import approval_relay

            if approval_relay.owner() != approval_relay.SURFACE_PHONE:
                return False
            if approval_relay.delegate(payload, approval_relay.SURFACE_PHONE,
                                       approvals.DEFAULT_TIMEOUT):
                self._log("approval sent to the phone")
                return True
        except Exception as exc:  # noqa: BLE001 - fall back to the local card
            print(f"[workspace] approval relay failed: {exc}", flush=True)
        return False

    def _watch_relayed_approvals(self) -> None:
        """Show cards another process handed to this window (a phone turn)."""
        seen: set[str] = set()
        while True:
            try:
                from freeda_app.runtime import approval_relay
                cards = approval_relay.pending_for(approval_relay.SURFACE_DESKTOP)
            except Exception:
                cards = []
            waiting: set[str] = set()
            for card in cards:
                request_id = str(card.get("id") or "")
                if not request_id:
                    continue
                waiting.add(request_id)
                if request_id in seen:
                    continue
                if self._emit("approval_request", card):
                    seen.add(request_id)
            seen &= waiting
            time.sleep(1.0)

    def _on_approval_closed(self, request_id: str, reason: str) -> None:
        """A request was withdrawn (e.g. its OpenCode turn stopped): drop the card."""
        try:
            from freeda_app.runtime import approval_relay
            approval_relay.withdraw(request_id)
        except Exception:
            pass
        self._emit("approval_closed", {"id": request_id, "reason": reason})

    def resolve_approval(self, request_id: str, approved: bool,
                         option: str = "",
                         answers: Optional[dict[str, Any]] = None) -> bool:
        """JS -> Python: the user answered an approval card."""
        payload = answers if isinstance(answers, dict) else {}
        try:
            from freeda_app.runtime import approvals

            ok = approvals.resolve(str(request_id or ""), bool(approved),
                                   option=str(option or ""), answers=payload)
            if not ok:
                # A card handed over by the phone: answer it in the relay.
                from freeda_app.runtime import approval_relay
                ok = approval_relay.answer(str(request_id or ""), bool(approved),
                                           str(option or ""), "", "workspace",
                                           answers=payload)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] resolve approval failed: {exc}", flush=True)
            return False
        self._log(("approved " if approved else "denied ") + str(request_id or ""))
        return ok

    def _log(self, msg: str) -> None:
        self._js(f"window.FreedaBridge && log({json.dumps(str(msg))})")

    def _begin_chat_journal(self, prompt: str) -> str:
        """Start durable progress capture for ordinary desktop chat turns."""
        mode = self._current_mode()
        # OpenCode/code turns publish their own session-scoped journal from the
        # native event stream; do not record that same activity a second time.
        if mode == "code":
            return ""
        session = ""
        try:
            from freeda_app.runtime import assistant
            from freeda_app.runtime import freeda_sessions as sessions

            client = getattr(assistant.Z, "c", None)
            path = client.active_session_path() if client is not None else ""
            if path:
                session = str(sessions.describe(Path(path)).get("id") or "")
        except Exception as exc:  # noqa: BLE001 - journaling stays best effort
            print(f"[workspace] chat journal session unavailable: {exc}", flush=True)
        try:
            from freeda_app.runtime import live_turn

            turn_id = live_turn.begin(prompt, "desktop", mode, session=session)
        except Exception:
            turn_id = None
        turn_id = str(turn_id or "")
        with self._lock:
            self._chat_journal_turn_id = turn_id
        return turn_id

    def _finish_chat_journal(self, status: str, reply: str = "", error: str = "",
                             note: str = "") -> None:
        with self._lock:
            turn_id = self._chat_journal_turn_id
            self._chat_journal_turn_id = ""
        if not turn_id:
            return
        try:
            from freeda_app.runtime import live_turn

            live_turn.finish(turn_id, status, reply=reply, error=error, note=note)
        except Exception:
            pass

    # -- client event sink -------------------------------------------------
    def _on_client_event(self, kind: str, payload: Optional[dict[str, Any]]) -> None:
        p = payload or {}
        # Mode changes must reach the UI even outside a workspace turn, so this
        # is handled before the active-turn guard below.
        if kind == "mode":
            mode = str(p.get("mode") or "")
            if mode:
                self._emit("mode", {"mode": mode})
            return
        with self._lock:
            if not self._active or self._stop:
                return

        if kind == "route":
            self._emit("route", {"label": p.get("label", "")})
        elif kind == "brain_switch":
            brain = str(p.get("brain", ""))
            label = p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}"
            self._emit("brain_switch", {
                "brain": brain, "label": label,
                "provider": p.get("provider", ""), "model": p.get("model", ""),
            })
            self._log(f"brain switch: {brain} -> {label}")
        elif kind == "brain_model":
            # The model this turn is running on, so the Model widget tracks the
            # chain instead of a static default. Code mode reports its own.
            self._emit("brain_model", {
                "brain": str(p.get("brain", "")),
                "label": p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}",
                "provider": p.get("provider", ""), "model": p.get("model", ""),
                "srv": str(p.get("srv", "")),
            })
        elif kind == "reasoning":
            text = str(p.get("text", ""))
            if text:
                self._emit("reasoning", {"text": text})
            # Deltas arrive per token; throttle so the activity log stays readable.
            now = time.monotonic()
            if now - self._last_reason >= 0.6:
                self._last_reason = now
                self._log("thinking: " + str(p.get("text", ""))[:80])
        elif kind == "tool_start":
            name = str(p.get("name", "tool"))
            call = str(p.get("call_id") or "")
            with self._lock:
                self._tool_seq += 1
                tid = f"t{self._tool_seq}"
                entry = (tid, time.monotonic())
                if call:
                    self._tool_calls[call] = entry
                else:
                    self._tool_ids.setdefault(name, []).append(entry)
            frame: dict[str, Any] = {"id": tid, "name": name,
                                     "args": p.get("args") or {}}
            for key in ("parent_call_id", "agent", "child_session"):
                if p.get(key):
                    frame[key] = p[key]
            self._emit("tool_start", frame)
        elif kind == "tool_end":
            name = str(p.get("name", "tool"))
            call = str(p.get("call_id") or "")
            with self._lock:
                stack = self._tool_ids.get(name) or []
                if call and call in self._tool_calls:
                    tid, started = self._tool_calls.pop(call)
                else:
                    tid, started = (
                        stack.pop(0) if stack else (f"t{self._tool_seq}", time.monotonic())
                    )
            ms = int((time.monotonic() - started) * 1000)
            frame = {"id": tid, "name": name,
                     "result": p.get("result") or "",
                     "error": bool(p.get("error")),
                     "ms": ms}
            for key in ("parent_call_id", "agent", "child_session"):
                if p.get(key):
                    frame[key] = p[key]
            self._emit("tool_end", frame)
        elif kind == "text":
            text = str(p.get("text", ""))
            if text:
                with self._lock:
                    self._streamed += text
                self._emit("text", {"text": text})
        elif kind == "error":
            self._emit("error", {"error": str(p.get("error", "unknown"))})
        elif kind == "notice":
            # Non-fatal status (retries, compaction, approvals, folder lock).
            note = {k: str(p.get(k) or "") for k in ("tone", "icon", "label", "detail")}
            self._emit("notice", note)
            self._log(note["label"] + (f": {note['detail'][:100]}" if note["detail"] else ""))
        elif kind in {"delegation_start", "delegation_end", "delegation_wait"}:
            # Keep this lifecycle in the canonical live-turn journal so every
            # bridge reader sees the same delegated-work progress.
            self._emit(kind, dict(p))
        elif kind == "model":
            self._emit("model", {k: str(p.get(k) or "") for k in ("backend", "id", "name")})
        elif kind == "opencode_session":
            session_id = str(p.get("session_id") or "")
            conv = str(p.get("conversation") or "")
            cwd = str(p.get("cwd") or "")
            if session_id and conv:
                from freeda_app.runtime import code_backend
                code_backend.register_session(conv, "opencode", session_id, cwd)
                self.watch_code_compactions(session_id, conv)

    # -- code backend ------------------------------------------------------
    def get_code_backend(self) -> dict[str, Any]:
        """Backend, folder and Copilot status for the composer's backend chip."""
        from freeda_app.runtime import code_backend
        from freeda_app.runtime import codex_agent
        from freeda_app.runtime import copilot_agent

        s = code_backend.settings()
        return {"backend": s["backend"], "folder": code_backend.folder(),
                "workdir": code_backend.workdir(), "copilot_model": s.get("copilot_model") or "",
                "codex_model": s.get("codex_model") or "",
                "copilot": copilot_agent.agent().status(),
                "codex": codex_agent.agent().status(),
                "busy": code_backend.holder(code_backend.workdir())}

    def set_code_backend(self, backend: str) -> dict[str, Any]:
        from freeda_app.runtime import code_backend
        from freeda_app.runtime import codex_agent
        from freeda_app.runtime import copilot_agent

        name = code_backend.set_backend(backend)
        if name == "copilot" and copilot_agent.available():
            copilot_agent.agent().start()
        elif name == "codex" and codex_agent.available():
            codex_agent.agent().start()
        self._log(f"code backend -> {_OpenCodeProjectService._BACKEND_NAMES.get(name, name)}")
        return self.get_code_backend()

    def set_code_folder(self, path: str) -> dict[str, Any]:
        from freeda_app.runtime import code_backend

        try:
            folder = code_backend.set_folder(path)
        except ValueError as exc:
            self._log(f"code folder: {exc}")
            return {**self.get_code_backend(), "error": str(exc)}
        if folder:
            self._log(f"code folder -> {folder}")
        return self.get_code_backend()

    def set_copilot_model(self, model: str) -> dict[str, Any]:
        from freeda_app.runtime import code_backend

        code_backend.update(copilot_model=str(model or ""))
        self._log(f"copilot model -> {model or 'auto'}")
        return self.get_code_backend()

    def set_codex_model(self, model: str) -> dict[str, Any]:
        from freeda_app.runtime import code_backend

        code_backend.update(codex_model=str(model or ""))
        self._log(f"codex model -> {model or 'default'}")
        return self.get_code_backend()

    def codex_models(self) -> dict[str, Any]:
        from freeda_app.runtime import codex_agent

        if not codex_agent.available():
            return {"models": [], "error": "Codex CLI not found (npm i -g @openai/codex)"}
        cx = codex_agent.agent()
        models = cx.models(wait=25.0)
        return {"models": models, "error": "" if models else (cx.status().get("error") or "Codex did not list models")}

    def copilot_models(self) -> dict[str, Any]:
        from freeda_app.runtime import copilot_agent

        if not copilot_agent.available():
            return {"models": [], "error": "github-copilot-sdk is not installed"}
        cp = copilot_agent.agent()
        models = cp.models(wait=25.0)
        status = cp.status()
        return {"models": models, "login": status.get("login", ""),
                "error": "" if models else (status.get("error") or "Copilot did not list models")}

    # -- modes -------------------------------------------------------------
    @property
    def _MODE_LABELS(self) -> dict[str, str]:
        """Mode display names, from the shared config (freeda.modes.json)."""
        try:
            from freeda_app.runtime import context as _ctx

            return dict(_ctx.MODE_LABELS)
        except Exception:  # noqa: BLE001 - a broken config must not block a switch
            return {"chat": "Chat Mode", "plan": "Brain Mode",
                    "work": "Work Mode", "code": "Code Mode"}

    def modes_info(self) -> dict[str, Any]:
        """The selectable modes and models, from the one shared config.

        The set is what this window can switch to (``_TOGGLES``); the labels,
        tiers and model names come from ``context`` (``freeda.modes.json``), so
        the mode dropdown and the phone read one source.
        """
        try:
            from freeda_app.runtime import context as ctx

            ctx.reload_tool_config()
            return {
                "default": ctx.DEFAULT_MODE,
                "modes": [{"id": m, "label": ctx.label_for_mode(m),
                           "tier": ctx.MODE_TIERS.get(m, "")} for m in self._TOGGLES],
                "models": list(ctx.MODELS),
            }
        except Exception as exc:  # noqa: BLE001 - never break the header
            return {"modes": [], "models": [], "error": f"{type(exc).__name__}: {exc}"}

    def _set_mode(self, mode: str) -> None:
        mode = str(mode or "").strip().lower()
        if mode in self._TOGGLES:
            self._mode = mode
        b, w, c = self._TOGGLES.get(mode, (0, 1, 0))
        try:
            from freeda_app.runtime import assistant

            assistant.set_modes(b, w, c)
        except Exception as exc:
            print(f"[workspace] set_modes failed: {exc}", flush=True)

    def _current_mode(self) -> str:
        """The mode in effect for this window: last applied, else the assistant's."""
        if self._mode:
            return self._mode
        try:
            from freeda_app.runtime import assistant

            m = assistant.get_modes()
        except Exception:
            return "chat"
        return ("code" if m.get("code") else "work" if m.get("work")
                else "plan" if m.get("brain") else "chat")

    def _conversation_title(self, conv: str) -> str:
        """The project session's title, for the mode-change card."""
        try:
            from freeda_app.runtime import code_backend

            rows = code_backend.read_turns(conv)
        except Exception:  # noqa: BLE001 - the card still renders without it
            return ""
        stored = str(code_backend.record(conv).get("title") or "").strip()
        if stored:
            return stored
        first = next((str(r.get("content") or "") for r in rows
                      if r.get("role") == "user"), "")
        return " ".join(first.split())[:80]

    def _chat_session_resumed(self) -> bool:
        """Whether the next turn continues a resumed PyClaw chat session.

        Mirrors ``_resolve_code_conversation``, which lands a turn in the
        resumed transcript whenever one is pinned. Falls back to the client's
        ``_resumed`` when no accessor is available.
        """
        client = self._client()
        if client is None:
            return False
        fn = getattr(client, "has_resumed_session", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:  # noqa: BLE001 - treat an error as not resumed
                return False
        return getattr(client, "_resumed", None) is not None

    def _open_session(self) -> tuple[str, str]:
        """Which session a turn would be recorded in now: ``(kind, where)``.

        A resumed chat session wins over the project conversation, mirroring
        ``_resolve_code_conversation`` (the next turn continues the resumed
        transcript wherever the pointer sits). Otherwise the open project
        conversation is the anchor. ``("", "")`` means neither is live, so a
        plain switch is not carded.
        """
        if self._chat_session_resumed():
            return "chat", self._chat_title
        if self._open_conv:
            return "project", self._conversation_title(self._open_conv)
        return "", ""

    def _confirm_mode_change(self, mode: str, previous: str, kind: str,
                             where: str) -> bool:
        """Ask the owner before a switch that would touch a live session.

        Returns True only when they approve. With no connected card sink (a
        headless run, or a window mid-load) the switch is allowed to proceed, so
        a missing UI can never wedge the mode change.
        """
        try:
            from freeda_app.runtime import approvals

            if not approvals.has_sink():
                return True
        except Exception:  # noqa: BLE001 - no broker, no confirmation
            return True
        label = self._MODE_LABELS
        if kind == "chat":
            heading = "Changing mode with a chat session resumed"
            meta_label = "Resumed chat"
            if where:
                context = (f'and the chat session "{where}" is still resumed. A turn '
                           "you send after the switch continues that transcript.")
            else:
                context = ("and a chat session is still resumed. A turn you send after "
                           "the switch continues that transcript.")
        else:
            heading = "Changing mode with a project session open"
            meta_label = "Open session"
            if where:
                context = (f'and the project session "{where}" is still open. A turn you '
                           "send after the switch is recorded in that session's conversation.")
            else:
                context = ("and a project session is still open. A turn you send after "
                           "the switch is recorded in that session's conversation.")
        try:
            decision = approvals.request_approval(
                title=heading,
                message=(
                    f"This window is switching from {label.get(previous, previous)} to "
                    f"{label.get(mode, mode)}, {context}"),
                meta=[{"label": "Mode",
                       "value": f"{label.get(previous, previous)} -> {label.get(mode, mode)}"},
                      {"label": meta_label, "value": where or self._open_conv}],
                question=f"Switch to {label.get(mode, mode)}?",
                approve_label=f"Switch to {label.get(mode, mode)}",
                deny_label=f"Stay in {label.get(previous, previous)}",
                kind="mode_change",
            )
        except Exception as exc:  # noqa: BLE001 - never block a mode change
            print(f"[workspace] mode-change approval failed: {exc}", flush=True)
            return True
        return bool(decision)

    # -- JS -> Python ------------------------------------------------------
    def ask(self, text: str, mode: str, files: Optional[list] = None) -> None:
        """Run one Freeda turn in the background; events stream over the bridge."""
        text = (text or "").strip()
        files = [f for f in (files or []) if isinstance(f, dict) and f.get("path")]
        if files:
            from freeda_app.runtime import attachments

            # Code agents open the files themselves; the other modes also get
            # small text files and PDF/Office text inlined (images are sent as
            # image parts by local_qwen_client).
            text = (text or "See the attached files.") + attachments.format_block(
                files, inline_text=(mode != "code"))
            self._log(f"attached {len(files)} file{'s' if len(files) != 1 else ''}")
        if not text:
            return
        self._set_mode(mode)
        with self._lock:
            self._active = True
            self._stop = False
            self._streamed = ""
            self._tool_ids = {}
            self._tool_calls = {}
        threading.Thread(target=self._run, args=(text,), daemon=True).start()

    def _run(self, text: str) -> None:
        started = time.monotonic()
        self._begin_chat_journal(text)
        reply, error, usage, context = "", None, {}, None
        result: dict[str, Any] = {}
        response_at = 0.0
        try:
            from freeda_app.runtime import assistant

            prompt_observer = getattr(self, "_prompt_observer", None)
            if callable(prompt_observer):
                result = assistant.ask(text, source="workspace",
                                       prompt_observer=prompt_observer) or {}
            else:
                result = assistant.ask(text, source="workspace") or {}
            response_at = time.time()
            reply = result.get("reply") or ""
            error = result.get("error")
            usage = result.get("usage") or {}
            context = result.get("_context")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

        with self._lock:
            stopped = self._stop
            streamed = self._streamed
            self._active = False
        if stopped:
            self._finish_chat_journal("stopped", note="The turn was stopped.")
            return

        if error:
            self._finish_chat_journal("error", error=str(error))
            self._emit("error", {"error": str(error)})
        elif reply:
            tail = reply[len(streamed):] if reply.startswith(streamed) else ""
            if tail:
                self._emit("text", {"text": tail})

            # TTS keeps assistant.busy set after the text is ready. Wait for it
            # so a quick follow-up doesn't bounce off "Freeda is still working."
            from freeda_app.runtime import assistant

            deadline = time.monotonic() + min(30.0, max(8.0, len(reply) * 0.06))
            while time.monotonic() < deadline:
                with self._lock:
                    should_stop = self._stop
                if should_stop:
                    self._finish_chat_journal("stopped", note="The turn was stopped.")
                    return
                if not getattr(assistant.Z, "b", False):
                    break
                time.sleep(0.1)

        client = self._client()
        sid = str(getattr(client, "last_usage_session", "") or "") if client else ""
        source = str(getattr(client, "last_usage_source", "") or "freeda") if client else "freeda"
        measured = _usage_context(source, sid)
        if measured:
            if isinstance(context, dict):
                measured = {**context, "session": measured.get("session")}
            context = measured
        if sid:
            self._js("window.FreedaBridge && FreedaBridge.setUsageSession && "
                     f"FreedaBridge.setUsageSession({json.dumps({'source': source, 'id': sid})})")
        if context:
            self._js("window.FreedaBridge && FreedaBridge.setContext("
                     f"{json.dumps(context)})")
        else:
            total = usage.get("total_tokens") if isinstance(usage, dict) else None
            if total:
                self._js(f"window.FreedaBridge && FreedaBridge.setContext({int(total)})")

        # Throughput: prefer the real number the client measured; fall back to
        # a rough reply-length estimate only when the client had none.
        tps = None
        if isinstance(context, dict):
            tps = context.get("tps")
        if not tps:
            elapsed = time.monotonic() - started
            if reply and elapsed >= 0.25:
                tps = round((len(reply) / 4) / elapsed, 1)
        if tps:
            self._js(f"window.FreedaBridge && FreedaBridge.setTps({float(tps):.1f})")
        else:
            self._js("window.FreedaBridge && FreedaBridge.setTps(null)")
        if reply:
            self._emit("turn_metrics", {
                "model": str(result.get("model") or ""),
                "tps": float(tps or 0.0),
                "response_at": response_at or time.time(),
            })
        self._finish_chat_journal("error" if error else "complete", reply=reply,
                                  error=str(error or ""))
        self._js("window.FreedaBridge && FreedaBridge.usageChanged && FreedaBridge.usageChanged()")
        self._emit("done", {})

    def set_mode(self, mode: str) -> dict[str, Any]:
        """JS -> Python: switch this window's mode, confirming with the owner.

        A plain switch applies at once. When a session a turn would land in is
        live -- a resumed chat transcript, or the project conversation code mode
        is pointed at -- the switch is confirmed through the approvals card
        first, so the owner catches a move that would otherwise record a turn in
        that session from another mode. Returns ``{"ok": bool, "mode": <mode now
        in effect>}``; a denied or timed-out card leaves the previous mode.
        """
        mode = str(mode or "").strip().lower()
        previous = self._current_mode()
        if mode not in self._TOGGLES:
            return {"ok": False, "mode": previous}
        if mode == previous:
            return {"ok": True, "mode": mode}
        kind, where = self._open_session()
        if kind and not self._confirm_mode_change(mode, previous, kind, where):
            self._set_mode(previous)
            self._emit("mode", {"mode": previous})
            self._log(f"mode change to {mode} cancelled")
            return {"ok": False, "mode": previous}
        self._set_mode(mode)
        self._log(f"mode -> {mode}")
        return {"ok": True, "mode": mode}

    def new_session(self) -> None:
        self._open_conv = ""
        self._chat_title = ""
        rotated = []
        try:
            from freeda_app.runtime import assistant

            client = getattr(assistant.Z, "c", None)
            if client is not None:
                rotated = client.reset_session()
        except Exception as exc:
            print(f"[workspace] new session failed: {exc}", flush=True)
        self._js("window.FreedaBridge && FreedaBridge.newSession && "
                 "FreedaBridge.newSession()")
        self._log("new session" + (f" · {len(rotated)} archived" if rotated else ""))

    def stop(self) -> None:
        with self._lock:
            self._stop = True
        aborted = False
        try:
            from freeda_app.runtime import assistant

            aborted = bool(assistant.stop())
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] stop failed: {exc}", flush=True)
        if not aborted:
            # The turn is owned by another process (the phone bridge). Drop a
            # stop marker the owner notices at its next stream event.
            try:
                from freeda_app.runtime import live_turn

                snap = live_turn.snapshot()
                turn_id = str(snap.get("id") or "")
                if turn_id and str(snap.get("status")) == "active":
                    aborted = live_turn.request_stop(turn_id)
            except Exception as exc:  # pragma: no cover - defensive
                print(f"[workspace] cross-surface stop failed: {exc}", flush=True)
        self._log("stop requested" + (" · turn aborted" if aborted else ""))

    def toggle_voice(self, on: bool) -> None:
        os.environ["FREEDA_TTS"] = "1" if on else "0"
        self._log(f"voice {'on' if on else 'off'}")


def _usage_context(source: str, session: str) -> Optional[dict[str, Any]]:
    """Measured gauge + totals for a session, or None when nothing is recorded."""
    if not session:
        return None
    try:
        from freeda_app.runtime import usage_metrics

        return usage_metrics.session_context(source, session)
    except Exception as exc:
        print(f"[workspace] usage context: {exc}", flush=True)
        return None


def _start_copilot() -> None:
    """Start Copilot's runtime early when it is the selected code backend."""
    try:
        import atexit

        from freeda_app.runtime import code_backend
        from freeda_app.runtime import codex_agent
        from freeda_app.runtime import copilot_agent

        atexit.register(copilot_agent.shutdown)
        atexit.register(codex_agent.shutdown)
        if code_backend.backend() == "copilot" and copilot_agent.available():
            copilot_agent.agent().start()
        elif code_backend.backend() == "codex" and codex_agent.available():
            codex_agent.agent().start()
    except Exception as exc:
        print(f"[workspace] copilot start: {exc}", flush=True)


def _stop_copilot() -> None:
    try:
        from freeda_app.runtime import codex_agent
        from freeda_app.runtime import copilot_agent

        threading.Thread(target=copilot_agent.shutdown, daemon=True).start()
        threading.Thread(target=codex_agent.shutdown, daemon=True).start()
    except Exception:
        pass


def _warm_usage() -> None:
    try:
        from freeda_app.runtime import usage_metrics

        usage_metrics.turns()
    except Exception:
        pass


def attach(win: webview.Window, api: Optional[WorkspaceApi] = None) -> WorkspaceApi:
    """Register the bridge against a window created by ``freeda.py``."""
    api = api or WorkspaceApi()
    api.attach(win)
    return api


# ---------------------------------------------------------------------------
# Standalone Launcher
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # Dock identity first: adopt() may re-exec into "Freeda Workspace.app", and
    # the rename must land before anything touches AppKit.
    IDENTITY.adopt(sys.argv[1:])
    IDENTITY.prepare()

    print("Starting Freeda Workspace...", flush=True)

    from freeda_app.runtime import assistant
    from freeda_app.runtime.local_qwen_client import LocalLMClient

    try:
        _client = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - report, then let the bridge surface it
        print(f"[workspace] model client failed to start: {exc}", flush=True)
        _client = None

    # The orb window is optional here; assistant tolerates orb_window() -> None.
    assistant.configure(client=_client, orb_window=lambda: None)

    api = WorkspaceApi()
    geo = {"width": 1280, "height": 850}
    geo.update(inplace_restart.saved_geometry("workspace"))
    window = webview.create_window(
        "Freeda Workspace",
        html=PAGE,
        js_api=api,
        min_size=(900, 600),
        frameless=True,
        easy_drag=False,
        on_top=False,
        transparent=True,
        **geo,
    )
    api.attach(window)
    window.events.loaded += api.sync_state
    # An in-place restart (SIGHUP from `freeda restart workspace`) re-execs this
    # script and reopens the window where it was (see ``inplace_restart``).
    inplace_restart.track(lambda: (window.x, window.y, window.width, window.height))
    inplace_restart.install("workspace",
                            before_restart=api.finish_live_turns_for_restart)
    webview.start(IDENTITY.on_gui_ready, debug=False)
