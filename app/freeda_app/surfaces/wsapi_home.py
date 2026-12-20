"""WorkspaceApi home/notifications/inbox surface methods.
Extracted methods of ``WorkspaceApi``."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import webview


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def attach(self, win: _facade().webview.Window) -> None:
    self._window = win
    threading.Thread(target=_facade()._warm_usage, daemon=True).start()
    try:
        win.events.closed += lambda *args: (self.unwatch_project_session(),
                                       self.stop_compaction_watch(),
                                       self._opencode_projects.close(),
                                       self._close_ide(),
                                       _facade()._stop_copilot())
    except Exception:
        pass
    threading.Thread(target=_facade()._start_copilot, daemon=True).start()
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
    page = _facade()._home_page()
    bell_rows, bell_unread = _facade()._notifications_bell_html()
    page = page.replace("<!--FREEDA_NOTIF_BELL_ROWS-->", bell_rows, 1)
    page = page.replace("<!--FREEDA_NOTIF_BELL_BADGE-->", str(bell_unread), 1)
    page = page.replace("<!--FREEDA_NOTIF_BELL_COUNT-->",
                        f"{bell_unread} unread" if bell_unread else "All read", 1)
    inbox = _facade()._gmail_inbox_html()
    page = page.replace("<!--FREEDA_INBOX-->", inbox["rows"], 1)
    page = page.replace("<!--FREEDA_INBOX_BADGE-->", inbox["badge"], 1)
    page = page.replace("<!--FREEDA_INBOX_MODE-->", inbox["mode"], 1)
    page = page.replace("<!--FREEDA_INBOX_REFRESH-->", inbox["refresh"], 1)
    page = page.replace("<!--FREEDA_INBOX_MORE-->", inbox.get("more", ""), 1)
    rrows, rdue = _facade()._reminders_html()
    page = page.replace("<!--FREEDA_REMINDERS-->", rrows, 1)
    page = page.replace("<!--FREEDA_REMINDERS_BADGE-->", f"{rdue} due", 1)
    career = _facade()._career_html()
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
    tasks = _facade()._tasks_html()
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
    page = page.replace("<!--FREEDA_BRIEF-->", _facade()._brief_card_html(), 1)
    page = page.replace("<!--FREEDA_BRIEF_JSON-->",
                        json.dumps(_facade()._brief_bullets_html()).replace("<", "\u003c"), 1)
    page = page.replace("<!--FREEDA_BRIEF_CAREER-->",
                        _facade()._brief_row_text("Career Discovery"), 1)
    page = page.replace("<!--FREEDA_BRIEF_REFLECTION-->",
                        _facade()._brief_row_text("Yesterday's Reflection"), 1)
    page = page.replace("<!--FREEDA_APPROVALS_JSON-->",
                        json.dumps(_facade()._approvals_counts()).replace("<", "\u003c"), 1)
    calendar = _facade()._calendar_html()
    page = page.replace("<!--FREEDA_CALENDAR-->", calendar["rows"], 1)
    page = page.replace("<!--FREEDA_CALENDAR_BADGE-->", calendar["badge"], 1)
    page = page.replace("<!--FREEDA_CALENDAR_DATE-->", calendar["date"], 1)
    page = page.replace("<!--FREEDA_CALENDAR_REFRESH-->", calendar.get("refresh", "0"), 1)
    page = page.replace("<!--FREEDA_HOME_ORB-->", _facade()._home_orb_page(), 1)
    page = page.replace("<!--IHSAN_REFRESH-->", _facade()._ihsan_refresh_html(), 1)
    page = _facade()._ihsan_fund_body(page)
    page = _facade()._ihsan_approvals(page)
    page = _facade()._ihsan_scans(page)
    page = _facade()._ihsan_inbox(page)
    return page


def ihsan_demo_dashboard(self) -> dict[str, Any]:
    """Write and open the Ihsan demo dashboard (no-op unless demo mode is on)."""
    try:
        from freeda_core.ihsan_demo import wiring

        return wiring.open_dashboard()
    except Exception as exc:  # noqa: BLE001 - never break the workspace
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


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
    if not _facade().m365_session.enabled():
        return {"ok": False, "error": "the Microsoft 365 account is off"}
    if not _facade().m365_session.available() or _facade().m365_session.owner_only_error():
        return {"ok": False, "error": _facade().m365_session.setup_hint() or "not ready"}
    snap = _facade()._outlook_calendar_fetch()
    return {"ok": not snap.get("error"), "count": len(snap.get("rows") or []),
            "error": snap.get("error") or ""}


def google_calendar_refresh(self) -> dict[str, Any]:
    """Refresh today's Google Calendar events for the Home calendar widget."""
    if not _facade().google_calendar.enabled():
        return {"ok": False, "error": "Google Calendar is off (FREEDA_GOOGLE_CALENDAR=0)"}
    if not _facade().google_calendar.available():
        return {"ok": False,
                "error": _facade().google_calendar.setup_hint() or "Google Calendar is not connected."}
    snap = _facade()._google_calendar_fetch()
    return {"ok": not snap.get("error"), "count": len(snap.get("rows") or []),
            "error": snap.get("error") or ""}


def inbox_refresh(self) -> dict[str, Any]:
    """Refresh the Home inbox caches (Gmail, and Outlook when enabled).

    Runs on a bridge thread, so a network read never blocks the UI. A no-op
    when the feature flag is off or Gmail is not configured.
    """
    if not _facade().gmail_inbox.enabled():
        return {"ok": False, "error": "the Home inbox is off (FREEDA_HOME_INBOX=0)"}
    if not _facade().gmail_inbox.available():
        return {"ok": False,
                "error": _facade().gmail_inbox.setup_hint() or "Gmail is not connected."}
    snap = _facade()._inbox_cache_fetch()
    count = len(snap.get("rows") or [])
    error = snap.get("error") or ""
    if _facade().outlook_inbox.enabled() and _facade().outlook_inbox.available():
        osnap = _facade()._outlook_inbox_fetch()
        count += len(osnap.get("rows") or [])
        error = error or (osnap.get("error") or "")
    return {"ok": not error, "count": count, "error": error}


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
    running = _facade().WorkspaceApi._APPLY_THREADS.get(str(jid))
    if running is not None and running.is_alive():
        return {"ok": True, "status": "running"}

    def _run() -> None:
        try:
            career_browser.start(str(jid), overrides=chosen)
        except Exception:  # noqa: BLE001 - the outcome lands in fill.json
            pass

    thread = threading.Thread(target=_run, daemon=True,
                              name=f"career-apply-{str(jid)[:8]}")
    _facade().WorkspaceApi._APPLY_THREADS[str(jid)] = thread
    thread.start()
    return {"ok": True, "status": "started"}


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


def _resolve_due_optional(cls, raw: Any, now: float) -> Optional[int]:
    """A due epoch, or ``None`` when empty (a task need not have a deadline)."""
    text = str(raw or "").strip()
    if not text:
        return None
    return cls._resolve_due_text(text, now)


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
    self._opencode_projects = _facade()._OpenCodeProjectService()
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
