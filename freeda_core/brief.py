"""One deterministic, owner-only daily brief, assembled from Freeda's own stores.

Sections: **Approvals** (live pending cards + memory-inbox proposals), **Inbox**
(needs-action mail), **Calendar** (today), **Career Discovery** (today's career
briefing) and **Yesterday's Reflection**. No model call — it assembles known
values, so it is cheap and repeatable, and a source that fails degrades to a line
rather than raising.

Written once per local day after ``FREEDA_BRIEF_HOUR`` (default 8) in
``FREEDA_BRIEF_TZ`` (default ``Africa/Nairobi``) to
``<principal_root>/briefs/YYYY-MM-DD.md`` (0600) with a ``.json`` sidecar.
Behind ``FREEDA_DAILY_BRIEF`` (default off).

Three optional capabilities sit behind their own default-off flags:
``FREEDA_BRIEF_REFRESH`` re-composes the brief on a timer and rewrites it only
when its content changed; ``FREEDA_BRIEF_NOTIFY`` raises one Home notification
per day; ``FREEDA_BRIEF_REMINDERS`` adds a reminder for what needs action.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

from . import paths, redact

OWNER = "owner"
ENV_FLAG = "FREEDA_DAILY_BRIEF"
ENV_HOUR = "FREEDA_BRIEF_HOUR"
ENV_TZ = "FREEDA_BRIEF_TZ"
#: The clocked refresh that keeps today's brief current (default off).
ENV_REFRESH = "FREEDA_BRIEF_REFRESH"
#: Seconds between refresh ticks (clamped to at least :data:`MIN_REFRESH_INTERVAL`).
ENV_REFRESH_INTERVAL = "FREEDA_BRIEF_REFRESH_INTERVAL"
#: Let the brief raise one Home notification per day (default off).
ENV_NOTIFY = "FREEDA_BRIEF_NOTIFY"
#: Let the brief add reminders for what needs action (default off).
ENV_REMINDERS = "FREEDA_BRIEF_REMINDERS"
DEFAULT_HOUR = 8
DEFAULT_TZ = "Africa/Nairobi"
DEFAULT_REFRESH_INTERVAL = 900
MIN_REFRESH_INTERVAL = 60
_TRUE = {"1", "true", "yes", "on"}
#: Keep ticket/mail titles short in the digest.
_SNIPPET = 120
#: The fields a content fingerprint covers — everything but the timestamps.
_STABLE_KEYS = ("headline", "approvals", "inbox", "calendar", "career", "reflection")


def _flag(name: str) -> bool:
    return str(os.environ.get(name) or "").strip().lower() in _TRUE


def enabled() -> bool:
    """The brief is off unless ``FREEDA_DAILY_BRIEF`` is a true word."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def refresh_enabled() -> bool:
    """The clocked refresh runs only when the brief and its refresh flag are on."""
    return enabled() and _flag(ENV_REFRESH)


def notify_enabled() -> bool:
    """The brief raises a Home notification only with the brief and flag on."""
    return enabled() and _flag(ENV_NOTIFY)


def reminders_enabled() -> bool:
    """The brief may add reminders only with the brief and flag on."""
    return enabled() and _flag(ENV_REMINDERS)


def refresh_interval() -> int:
    """Seconds between refresh ticks (``FREEDA_BRIEF_REFRESH_INTERVAL``)."""
    try:
        raw = int(os.environ.get(ENV_REFRESH_INTERVAL) or DEFAULT_REFRESH_INTERVAL)
    except (TypeError, ValueError):
        raw = DEFAULT_REFRESH_INTERVAL
    return max(MIN_REFRESH_INTERVAL, raw)


def loop_interval() -> int:
    """Seconds the bridge waits between brief ticks (the old 900 s when refresh is off)."""
    return refresh_interval() if refresh_enabled() else 900


def timezone_name() -> str:
    return str(os.environ.get(ENV_TZ) or DEFAULT_TZ).strip() or DEFAULT_TZ


def scheduled_hour() -> int:
    """The local hour the run is due (``FREEDA_BRIEF_HOUR``)."""
    try:
        return max(0, min(23, int(os.environ.get(ENV_HOUR, DEFAULT_HOUR))))
    except (TypeError, ValueError):
        return DEFAULT_HOUR


def _tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(timezone_name())
    except Exception:  # noqa: BLE001 - a missing tz database is not fatal
        return _dt.timezone(_dt.timedelta(hours=3), "EAT")


def local_date(ts: Optional[float] = None) -> _dt.date:
    return _dt.datetime.fromtimestamp(float(ts if ts is not None else time.time()),
                                      _tz()).date()


def local_day(ts: Optional[float] = None) -> str:
    return local_date(ts).isoformat()


# --------------------------------------------------------------------------- storage
def briefs_dir(principal: str = OWNER) -> Path:
    return paths.principal_root(principal) / "briefs"


def path_for(principal: str, day: str) -> Path:
    return briefs_dir(principal) / f"{day}.md"


def _data_path(principal: str, day: str) -> Path:
    return briefs_dir(principal) / f"{day}.json"


def read(principal: str = OWNER, day: Optional[str] = None) -> Optional[dict[str, Any]]:
    """The saved brief for a day, or ``None`` when there is none."""
    key = str(day or local_day())
    try:
        text = path_for(principal, key).read_text(encoding="utf-8")
    except OSError:
        return None
    data: dict[str, Any] = {}
    try:
        loaded = json.loads(_data_path(principal, key).read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        data = {}
    return {"day": key, "text": text, **data}


# --------------------------------------------------------------------------- sections
def _one_line(value: Any, limit: int = _SNIPPET) -> str:
    return " ".join(str(value or "").split())[:limit]


def _section_approvals() -> dict[str, Any]:
    """Live pending approval cards (if the UI is up) plus inbox proposals."""
    actions = 0
    try:
        import approvals

        actions = int(approvals.BROKER.pending_count())
    except Exception:  # noqa: BLE001 - a missing broker is simply zero
        actions = 0
    proposals = 0
    try:
        from . import mem

        proposals = len(mem.proposed(OWNER, k=100))
    except Exception:  # noqa: BLE001
        proposals = 0
    return {"actions": actions, "proposals": proposals, "total": actions + proposals}


def _section_inbox() -> dict[str, Any]:
    """Needs-action mail from Gmail (and Outlook when enabled)."""
    import recent_updates

    count = 0
    items: list[dict[str, str]] = []
    error = ""
    try:
        import gmail_inbox

        rows, gerr = gmail_inbox.fetch(limit=15,
                                       query=recent_updates.EMAIL_NEEDS_ACTION_QUERY)
        count += len(rows or [])
        items += [{"subject": _one_line(r.get("subject") or "(no subject)")}
                  for r in (rows or [])[:3]]
        error = error or gerr
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    try:
        import outlook_inbox

        if outlook_inbox.enabled():
            orows, oerr = outlook_inbox.fetch(limit=15)
            count += len(orows or [])
            error = error or oerr
    except Exception:  # noqa: BLE001 - Outlook is optional
        pass
    if error and not count:
        return {"count": 0, "items": [], "error": error}
    return {"count": count, "items": items, "error": ""}


def _section_calendar(now: Optional[float] = None) -> dict[str, Any]:
    """Today's sessions: local events plus Google and Outlook when configured.

    When a remote calendar is refused, the failure is kept so the brief can say
    "unavailable" instead of a misleading "0 sessions".
    """
    day = local_day(now)
    starts: list[float] = []
    count = 0
    failed: list[str] = []
    try:
        from . import calendar as cal

        for row in cal.today(now):
            if str(row.get("kind") or "") == "event":
                count += 1
                if row.get("start"):
                    starts.append(float(row["start"]))
    except Exception:  # noqa: BLE001 - the local calendar is best-effort
        pass
    for module in ("google_calendar", "m365_calendar"):
        name = "Google" if module.startswith("google") else "Outlook"
        try:
            mod = __import__(module)
            rows, err = mod.fetch_events(day, day, limit=20)
            if err:
                failed.append(name)
            for row in (rows or []):
                count += 1
                if row.get("start"):
                    starts.append(float(row["start"]))
        except Exception:  # noqa: BLE001 - an unconfigured source is simply skipped
            failed.append(name)
    first = ""
    if starts:
        live = [s for s in starts if s > 0]
        if live:
            first = time.strftime("%H:%M", time.localtime(min(live)))
    return {"count": count, "first": first,
            "error": "" if count else ", ".join(dict.fromkeys(failed))}


def _section_career(now: Optional[float] = None) -> dict[str, Any]:
    """Today's career briefing: matches (roles above threshold), new postings, drafts."""
    try:
        from .career import briefing

        data = briefing.read(local_day(now))
    except Exception:  # noqa: BLE001
        data = None
    if not data:
        return {"ready": False, "matches": 0, "new": 0, "top": "", "drafts": 0}
    counts = data.get("counts") or {}
    jobs = data.get("jobs") or []
    top = ""
    if jobs and isinstance(jobs[0], dict):
        job = jobs[0]
        title = _one_line(job.get("title") or "(no title)")
        company = _one_line(job.get("company"))
        score = job.get("score")
        top = title + (f" @ {company}" if company else "") \
            + (f" ({score})" if score is not None else "")
    drafts = 0
    try:
        from .career import store as career_store

        drafts = len(career_store.list_jobs(state="tailored"))
    except Exception:  # noqa: BLE001
        drafts = 0
    return {"ready": True, "matches": len(jobs), "new": int(counts.get("new") or 0),
            "top": top, "drafts": drafts}


def _section_reflection(now: Optional[float] = None) -> dict[str, Any]:
    """Yesterday's reflection: turns, one learned item, open items."""
    try:
        from . import reflection

        day = local_date(now) - _dt.timedelta(days=1)
        saved = reflection.read(OWNER, day)
    except Exception:  # noqa: BLE001
        saved = None
    if not saved:
        return {"ready": False, "turns": 0, "learned": "", "open": 0}
    turns = saved.get("turns") or {}
    learned = saved.get("learned") or []
    working = saved.get("working") or {}
    first = ""
    if learned and isinstance(learned[0], dict):
        first = _one_line(learned[0].get("text"))
    return {"ready": True, "turns": int(turns.get("count") or 0), "learned": first,
            "open": len(working.get("open") or [])}


def compose(now: Optional[float] = None, *,
            sources: Optional[dict[str, Callable[[], dict[str, Any]]]] = None
            ) -> dict[str, Any]:
    """Assemble the brief. ``sources`` overrides a section (tests)."""
    override = sources or {}

    def build(name: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        if name in override:
            try:
                return override[name]()
            except Exception as exc:  # noqa: BLE001 - a supplied source must not break us
                return {"error": f"{type(exc).__name__}: {exc}"}
        return fn()

    approvals = build("approvals", _section_approvals)
    inbox = build("inbox", _section_inbox)
    calendar = build("calendar", lambda: _section_calendar(now))
    career = build("career", lambda: _section_career(now))
    reflection = build("reflection", lambda: _section_reflection(now))

    bits = []
    if approvals.get("total"):
        bits.append(f"{approvals['total']} waiting")
    if inbox.get("count"):
        bits.append(f"{inbox['count']} inbox")
    if calendar.get("count"):
        bits.append(f"{calendar['count']} today")
    if career.get("matches"):
        bits.append(f"{career['matches']} matches")
    return {
        "day": local_day(now),
        "timezone": timezone_name(),
        "generated": int(now if now is not None else time.time()),
        "headline": " · ".join(bits) or "Quiet day",
        "approvals": approvals,
        "inbox": inbox,
        "calendar": calendar,
        "career": career,
        "reflection": reflection,
    }


def brief_lines(data: dict[str, Any]) -> list[tuple[str, str]]:
    """The five ``(label, text)`` lines — the one place the wording lives.

    Both the Markdown render and the Home/design cards build from this, so the
    wording never drifts between surfaces.
    """
    approvals = data.get("approvals") or {}
    inbox = data.get("inbox") or {}
    calendar = data.get("calendar") or {}
    career = data.get("career") or {}
    reflection = data.get("reflection") or {}

    approvals_text = (f"{approvals.get('total', 0)} waiting "
                      f"({approvals.get('actions', 0)} actions, "
                      f"{approvals.get('proposals', 0)} proposals).")
    if inbox.get("error") and not inbox.get("count"):
        inbox_text = f"unavailable ({_one_line(inbox.get('error'))})."
    else:
        inbox_text = f"{inbox.get('count', 0)} priority threads awaiting review."

    cal_count = int(calendar.get("count") or 0)
    if cal_count:
        first = calendar.get("first")
        when = f", the first at {first}" if first else ""
        calendar_text = f"{cal_count} session{'s' if cal_count != 1 else ''} today{when}."
    elif calendar.get("error"):
        calendar_text = f"unavailable ({calendar['error']})."
    else:
        calendar_text = "no sessions today."

    if not career.get("ready"):
        career_text = "no briefing today."
    else:
        matches = int(career.get("matches") or 0)
        new = int(career.get("new") or 0)
        drafts = int(career.get("drafts") or 0)
        drafts_txt = f"{drafts} draft{'s' if drafts != 1 else ''} ready"
        if matches:
            top = f" Top: {career.get('top')}." if career.get("top") else ""
            career_text = (f"{matches} match{'es' if matches != 1 else ''} today."
                           f"{top} {drafts_txt}.")
        else:
            career_text = (f"no role met the threshold today ({new} new posting"
                           f"{'s' if new != 1 else ''}). {drafts_txt}.")

    if not reflection.get("ready"):
        reflection_text = "none saved."
    else:
        learned = (f" Learned: {reflection.get('learned')}."
                   if reflection.get("learned") else "")
        reflection_text = (f"{reflection.get('turns', 0)} turns.{learned} "
                           f"{reflection.get('open', 0)} open items remain.")
    return [("Approvals", approvals_text), ("Inbox", inbox_text),
            ("Calendar", calendar_text), ("Career Discovery", career_text),
            ("Yesterday's Reflection", reflection_text)]


def render(data: dict[str, Any]) -> str:
    """The brief as Markdown."""
    day = str(data.get("day") or "")
    out = [f"# Daily brief — {day} ({data.get('timezone') or timezone_name()})",
           f"_{data.get('headline') or ''}_", ""]
    out += [f"- **{label}:** {text}" for label, text in brief_lines(data)]
    return "\n".join(out) + "\n"


def fingerprint(data: dict[str, Any]) -> str:
    """A stable hash of the brief's meaningful content (timestamps excluded)."""
    payload = {key: data.get(key) for key in _STABLE_KEYS}
    blob = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _write(day: str, data: dict[str, Any], *, now: float) -> dict[str, Any]:
    """Render and persist the brief, stamped with its content fingerprint."""
    stamped = {**data, "fingerprint": fingerprint(data), "updated": int(now)}
    text, _counts = redact.redact(render(stamped))
    paths.write_private(path_for(OWNER, day), text)
    paths.write_private(_data_path(OWNER, day),
                        json.dumps(stamped, indent=2, default=str) + "\n")
    return stamped


def reminders_for(data: dict[str, Any], *,
                  now: Optional[float] = None) -> list[dict[str, Any]]:
    """The reminders today's brief warrants, deduped later by ``source``.

    Deterministic and model-free: only what is clearly actionable today. The
    first rule is the pending-approvals backlog; the table grows from here.
    """
    now_ts = int(now if now is not None else time.time())
    day = str(data.get("day") or local_day(now_ts))
    rows: list[dict[str, Any]] = []
    total = int((data.get("approvals") or {}).get("total") or 0)
    if total:
        rows.append({
            "text": f"Clear today's approvals ({total} waiting)",
            "due": now_ts + 2 * 3600,
            "source": f"brief:{day}:approvals",
        })
    return rows


def _deliver_reminders(rows: list[dict[str, Any]]) -> int:
    """Add the reminders not already present (matched on ``source``)."""
    if not rows:
        return 0
    from . import reminders as store

    existing = {str(row.get("source") or "") for row in store.items()}
    added = 0
    for row in rows:
        if row["source"] in existing:
            continue
        try:
            store.add(OWNER, row["text"], row["due"], source=row["source"])
            existing.add(row["source"])
            added += 1
        except Exception:  # noqa: BLE001 - a reminder must not fail the brief
            pass
    return added


def _deliver_notification(data: dict[str, Any]) -> None:
    """One Home notification for the day's brief (the bell, not just a banner)."""
    from . import notifications

    try:
        notifications.add(OWNER, "Daily brief", str(data.get("headline") or ""),
                          level="info", source="brief")
    except Exception:  # noqa: BLE001 - a notification must not fail the brief
        pass


def maybe_run(now: Optional[float] = None, *,
              notify: Optional[Callable[[dict[str, Any]], None]] = None,
              sources: Optional[dict[str, Callable[[], dict[str, Any]]]] = None
              ) -> Optional[dict[str, Any]]:
    """Write and announce today's brief once it is due; else ``None``."""
    if not enabled():
        return None
    stamp = float(now if now is not None else time.time())
    local = _dt.datetime.fromtimestamp(stamp, _tz())
    if local.hour < scheduled_hour():
        return None
    day = local.date().isoformat()
    if path_for(OWNER, day).exists():
        return None
    data = compose(now=stamp, sources=sources)
    _write(day, data, now=stamp)
    if notify is not None:
        try:
            notify({"label": "Daily brief", "detail": data.get("headline") or "",
                    "tone": "info", "icon": "sun", "source": "brief"})
        except Exception:  # noqa: BLE001 - a notice must never fail the brief
            pass
    if notify_enabled():
        _deliver_notification(data)
    if reminders_enabled():
        _deliver_reminders(reminders_for(data, now=stamp))
    return data


def refresh(now: Optional[float] = None, *,
            sources: Optional[dict[str, Callable[[], dict[str, Any]]]] = None
            ) -> Optional[dict[str, Any]]:
    """Re-compose today's brief and rewrite it only when its content changed.

    The clocked companion to :func:`maybe_run`. It never writes before the hour
    and never creates the file (so it cannot pre-empt the first write or pre-run
    a new day); an unchanged fingerprint is a no-op. Returns the rewritten
    snapshot, else ``None``.
    """
    if not refresh_enabled():
        return None
    stamp = float(now if now is not None else time.time())
    local = _dt.datetime.fromtimestamp(stamp, _tz())
    if local.hour < scheduled_hour():
        return None
    day = local.date().isoformat()
    if not path_for(OWNER, day).exists():
        return None
    data = compose(now=stamp, sources=sources)
    saved = read(OWNER, day) or {}
    if saved.get("fingerprint") == fingerprint(data):
        return None
    _write(day, data, now=stamp)
    if reminders_enabled():
        _deliver_reminders(reminders_for(data, now=stamp))
    return data
