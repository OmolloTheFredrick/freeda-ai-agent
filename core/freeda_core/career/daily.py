"""The daily career run: search, score, write one briefing, announce it once.

Idempotent per local day, like ``freeda_core.reflection.maybe_run``. The run is
unattended, so it **never opens an approval card** (jobs propose; they do not
ask), and a failure is logged and retried on the next tick rather than killing
the bridge.

Order (``docs/CAREER_AGENT_PLAN.md`` §8):
  1. flag off / before the hour / today's briefing exists → nothing;
  2. no profile → a one-line setup briefing;
  3. search the preferences (Exa);
  4. upsert into the store;
  5. score the new postings on the ``utility`` tier (cap), skipping a cooling
     route with a note;
  6. write ``briefings/YYYY-MM-DD.md`` + ``.json``;
  7. announce it once (the bridge passes a notifier that also pushes to phones).
"""
from __future__ import annotations

import datetime as _dt
import os
import time
from typing import Any, Callable, Optional

from . import enabled, profile as prof, search, store
from . import briefing, score

DEFAULT_HOUR = 6
DEFAULT_TZ = "Africa/Nairobi"


def hour() -> int:
    """The local hour the run becomes due (``FREEDA_CAREER_HOUR``)."""
    try:
        return max(0, min(23, int(os.environ.get("FREEDA_CAREER_HOUR", DEFAULT_HOUR))))
    except (TypeError, ValueError):
        return DEFAULT_HOUR


def timezone_name() -> str:
    return (os.environ.get("FREEDA_CAREER_TZ")
            or os.environ.get("FREEDA_REFLECTION_TZ")
            or DEFAULT_TZ)


def _tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(timezone_name())
    except Exception:  # noqa: BLE001 - a missing tz database is not fatal
        return _dt.timezone(_dt.timedelta(hours=3), "EAT")


def local_day(now: Optional[float] = None) -> str:
    return _dt.datetime.fromtimestamp(now if now is not None else time.time(),
                                      _tz()).date().isoformat()


def due(*, now: Optional[float] = None) -> bool:
    """Whether the run should happen at this moment."""
    if not enabled():
        return False
    moment = _dt.datetime.fromtimestamp(now if now is not None else time.time(), _tz())
    if moment.hour < hour():
        return False
    return not briefing.exists(local_day(now))


def maybe_run(*, now: Optional[float] = None,
              notify: Optional[Callable[[dict[str, Any]], None]] = None,
              client: Any = None) -> Optional[dict[str, Any]]:
    """Run the daily job when due. Returns the briefing data, or ``None``."""
    if not due(now=now):
        return None
    return run(now=now, notify=notify, client=client)


def run(*, now: Optional[float] = None,
        notify: Optional[Callable[[dict[str, Any]], None]] = None,
        client: Any = None) -> dict[str, Any]:
    """One run, whether or not it was due (``career_briefing run_now``)."""
    day = local_day(now)
    prefs = prof.read_prefs()
    cv = prof.read_cv()
    cap = prof.daily_cap()
    counts = {"seen": 0, "new": 0, "known": 0, "dismissed": 0, "scored": 0, "cap": cap}

    if not cv or not search.build_queries(prefs):
        data = {"setup": True, "counts": counts,
                "note": "Set your CV and preferences, then run again."}
        written = briefing.write(day, data)
        _announce(written, notify)
        return written

    postings = _search_blocking(prefs, cap)
    postings.extend(_email_blocking(cap))
    counts["seen"] = len(postings)
    for posting in postings:
        outcome = store.upsert(posting)
        if outcome["dismissed"]:
            counts["dismissed"] += 1
        elif outcome["created"]:
            counts["new"] += 1
        else:
            counts["known"] += 1

    ready, route_detail = score.route_ready()
    jobs: list[dict[str, Any]] = []
    note = ""
    if not ready:
        note = f"scoring skipped: {route_detail}"
    else:
        fresh = [row for row in store.list_jobs(state="new", limit=cap)]
        for row in fresh:
            result = _score_blocking(row, cv, client)
            store.set_score(row["id"], result["score"], result["reasons"])
            if not result.get("valid"):
                note = (note + "; " if note else "") + f"unscored: {result.get('error')}"
            counts["scored"] += 1
            updated = store.get(row["id"]) or row
            if result["score"] >= int(prefs.get("threshold") or 0):
                jobs.append(_job_view(updated))
                store.set_state(row["id"], "briefed")

    data = {"setup": False, "counts": counts, "note": note, "jobs": jobs,
            "threshold": int(prefs.get("threshold") or 0), "route": route_detail}
    written = briefing.write(day, data)
    _announce(written, notify)
    return written


def _job_view(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": row.get("id"), "title": row.get("title"), "company": row.get("company"),
            "location": row.get("location"), "score": row.get("score"),
            "reasons": row.get("reasons") or [], "url": row.get("canonical_url")}


def _announce(data: dict[str, Any], notify: Optional[Callable[[dict[str, Any]], None]]) -> None:
    notice = {"label": briefing.headline(data.get("counts") or {}),
              "detail": str(data.get("note") or "Open the briefing for the shortlist."),
              "tone": "info", "icon": "briefcase", "source": "career"}
    if notify is not None:
        try:
            notify(notice)
        except Exception:  # noqa: BLE001 - a notice must not fail the run
            pass
        return
    try:
        from freeda_app.shared import recent_notices

        recent_notices.emit([notice])
    except Exception:  # noqa: BLE001 - a notice must not fail the run
        pass


def _search_blocking(prefs: dict[str, Any], cap: int) -> list[dict[str, Any]]:
    """Run the async search from a worker thread (the bridge loop awaits us via
    ``asyncio.to_thread``)."""
    import asyncio

    return asyncio.run(search.from_prefs(prefs, limit=cap))


def _email_blocking(cap: int) -> list[dict[str, Any]]:
    """Job-alert leads from the inbox, when the email source is enabled."""
    import asyncio

    from . import inbox

    if not inbox.enabled():
        return []
    try:
        return asyncio.run(inbox.scan(limit=cap))
    except Exception:  # noqa: BLE001 - a mail failure must not stop the daily run
        return []


def _score_blocking(row: dict[str, Any], cv: str, client: Any) -> dict[str, Any]:
    import asyncio

    posting = {"url": row.get("canonical_url") or "", "title": row.get("title") or "",
               "company": row.get("company") or "", "location": row.get("location") or "",
               "snippet": row.get("description") or ""}
    return asyncio.run(score.score_posting(posting, cv, client=client))
