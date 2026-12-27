"""The workspace home feed's calendar and tasks rendering.
Split from ``workspace_homefeed``; facade-routed the same way."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _outlook_calendar_state() -> dict[str, Any]:
    """Today's Outlook events from the cache: the rows and whether to refresh."""
    if not (_facade().m365_session.enabled() and _facade().m365_session.available()):
        return {"rows": [], "refresh": "0"}
    with _facade()._OUTLOOK_CAL_LOCK:
        snap = dict(_facade()._OUTLOOK_CAL_CACHE)
    fresh = (snap.get("status") == "ready"
             and (time.time() - float(snap.get("at") or 0.0)) < _facade()._OUTLOOK_CAL_TTL)
    return {"rows": list(snap.get("rows") or []), "refresh": "0" if fresh else "1"}


def _outlook_calendar_fetch() -> dict[str, Any]:
    """Read today's Outlook events into the cache (bridge thread only)."""
    import datetime as _dt

    today = _dt.date.today().isoformat()
    try:
        rows, error = _facade().m365_calendar.fetch_events(today, today, limit=50)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _facade()._OUTLOOK_CAL_LOCK:
        _facade()._OUTLOOK_CAL_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                   "status": "ready"})
        return dict(_facade()._OUTLOOK_CAL_CACHE)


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


def _google_calendar_state() -> dict[str, Any]:
    """Today's Google Calendar events from the cache: the rows and whether to refresh."""
    if not (_facade().google_calendar.enabled() and _facade().google_calendar.available()):
        return {"rows": [], "refresh": "0"}
    with _facade()._GOOGLE_CAL_LOCK:
        snap = dict(_facade()._GOOGLE_CAL_CACHE)
    fresh = (snap.get("status") == "ready"
             and (time.time() - float(snap.get("at") or 0.0)) < _facade()._GOOGLE_CAL_TTL)
    return {"rows": list(snap.get("rows") or []), "refresh": "0" if fresh else "1"}


def _google_calendar_fetch() -> dict[str, Any]:
    """Read today's Google Calendar events into the cache (bridge thread only)."""
    import datetime as _dt

    today = _dt.date.today().isoformat()
    try:
        rows, error = _facade().google_calendar.fetch_events(today, today, limit=50)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _facade()._GOOGLE_CAL_LOCK:
        _facade()._GOOGLE_CAL_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                  "status": "ready"})
        return dict(_facade()._GOOGLE_CAL_CACHE)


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


def _approvals_counts() -> dict[str, int]:
    """Live approvals-hub counts: pending cards + memory-inbox proposals."""
    actions = 0
    try:
        from freeda_app.runtime import approvals

        actions = int(approvals.BROKER.pending_count())
    except Exception:  # noqa: BLE001 - a missing broker is simply zero
        actions = 0
    weekly = 0
    try:
        from freeda_core import mem

        weekly = len(mem.proposed("owner", k=100))
    except Exception:  # noqa: BLE001
        weekly = 0
    ihsan = 0
    if _facade()._ihsan_demo_on():
        try:
            from freeda_core.ihsan_demo import home

            ihsan = int(home.approvals_count())
        except Exception:  # noqa: BLE001 - a broken demo is simply zero
            ihsan = 0
    return {"actions": actions, "weekly": weekly, "plan": 0, "ihsan": ihsan}


def _brief_saved() -> dict[str, Any] | None:
    """Today's saved brief (``FREEDA_DAILY_BRIEF``), or ``None``. Never raises."""
    try:
        from freeda_core import brief

        if not brief.enabled():
            return None
        return brief.read()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return None


def _brief_lines_map() -> dict[str, str]:
    """The brief's lines keyed by label (empty when there is no brief)."""
    saved = _brief_saved()
    if not saved:
        return {}
    try:
        from freeda_core import brief

        return {label: text for label, text in brief.brief_lines(saved)}
    except Exception:  # noqa: BLE001
        return {}


def _brief_bullets_html() -> str:
    """The brief as the Home design's bullet list, for the "Your brief" card."""
    saved = _brief_saved()
    if not saved:
        return ""
    import html as _html

    try:
        from freeda_core import brief

        rows = brief.brief_lines(saved)
    except Exception:  # noqa: BLE001
        return ""
    items = "".join(
        '<li><span class="text-slate-200">' + _html.escape(label) + ':</span> '
        + _html.escape(text) + '</li>' for label, text in rows)
    return ('<p class="text-[#cbd5e1]">Your brief for today is ready '
            '(<span class="text-white font-medium">' + str(len(rows))
            + ' items</span>):</p>'
            '<ul class="list-disc pl-5 space-y-1 text-xs text-[#94a3b8]">'
            + items + '</ul>')


def _brief_row_text(label: str) -> str:
    """One brief line's text (escaped) for a design card row."""
    import html as _html

    return _html.escape(_brief_lines_map().get(label, ""))


def _brief_card_html() -> str:
    """The Home daily-brief card: today's saved brief (``FREEDA_DAILY_BRIEF``).

    Read-only and never touches the network: it shows what the 08:00 loop already
    wrote, or nothing when the feature is off or no brief exists yet.
    """
    import html as _html

    saved = _brief_saved()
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


def _calendar_event_over(row: dict[str, Any], now: float) -> bool:
    """True for a calendar event whose end time has passed."""
    if str(row.get("kind")) not in ("event", "outlook", "google"):
        return False
    end = row.get("end")
    if not end:
        return False
    try:
        return int(end) <= float(now)
    except (TypeError, ValueError):
        return False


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
    # An event that has already ended drops off the widget (it stays in the store).
    rows = [row for row in rows if not _calendar_event_over(row, now)]
    refresh = "1" if (outlook["refresh"] == "1" or google["refresh"] == "1") else "0"

    return {
        "rows": "".join(row_html(r) for r in rows[:16]),
        "badge": f"{len(rows)} today" if rows else "Nothing today",
        "date": date_label,
        "refresh": refresh,
    }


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

