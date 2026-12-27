"""A daily, owner-only reflection of what actually happened.

Once a day — or whenever the owner asks — Freeda writes one file per local day
summarising what was done, implemented, learned, listened to and watched, and
what is still in progress. The evidence is drawn from state Freeda already
keeps, so the summary is grounded rather than guessed:

* the turn archive (what was said, and how much),
* the git log of the active project folder (what was implemented),
* the shared media play history — every device writes to the same store, so
  "listened to" covers all devices, not just this one,
* the long-term memory store (what was learned),
* archived tool calls (the day's activity), and
* the working notebook (what is still open).

Days are local: ``FREEDA_REFLECTION_TZ`` (default ``Africa/Nairobi``, EAT,
UTC+3). Files live at
``<home>/principals/<principal>/reflections/YYYY-MM-DD.md`` (0600), with a
sidecar ``.json`` holding the structured data and the memory ids it wrote.
Generation is idempotent: a second call for the same day returns the saved
file unless ``force`` is set.

Standard library only at import; ``media_store`` and ``code_backend`` are
imported lazily so this module stays cheap for the bridge to load.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Optional

from . import archive, mem, paths, redact, session_model, working

OWNER = session_model.OWNER

#: The owner's timezone; EAT (Africa/Nairobi) is UTC+3 with no DST.
TIMEZONE = os.environ.get("FREEDA_REFLECTION_TZ", "Africa/Nairobi")
#: Local hour after which the scheduled run is due.
DEFAULT_HOUR = 21

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday",
             "saturday", "sunday")
_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y",
                 "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y")


def enabled() -> bool:
    """Reflection is on unless ``FREEDA_REFLECTION=0``."""
    return os.environ.get("FREEDA_REFLECTION", "1").strip() != "0"


def _tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(TIMEZONE)
    except Exception:  # noqa: BLE001 - a missing tz database is not fatal
        return _dt.timezone(_dt.timedelta(hours=3), "EAT")


def scheduled_hour() -> int:
    """The local hour the daily run is due (``FREEDA_REFLECTION_HOUR``)."""
    try:
        return max(0, min(23, int(os.environ.get("FREEDA_REFLECTION_HOUR", DEFAULT_HOUR))))
    except (TypeError, ValueError):
        return DEFAULT_HOUR


# --------------------------------------------------------------------------- days

def local_date(ts: Optional[float] = None) -> _dt.date:
    """The local calendar date of an epoch, default now."""
    when = float(ts if ts is not None else time.time())
    return _dt.datetime.fromtimestamp(when, _tz()).date()


def day_bounds(day: _dt.date) -> tuple[float, float]:
    """``[start, end)`` epoch seconds covering one local day."""
    start = _dt.datetime(day.year, day.month, day.day, tzinfo=_tz())
    return start.timestamp(), (start + _dt.timedelta(days=1)).timestamp()


def parse_day(value: Any = "", *, now: Optional[float] = None) -> _dt.date:
    """Resolve 'today', 'yesterday', a weekday name, or a date string."""
    text = str(value or "").strip().lower()
    today = local_date(now)
    if not text or text in ("today", "tonight"):
        return today
    if text == "yesterday":
        return today - _dt.timedelta(days=1)
    if text == "tomorrow":
        return today + _dt.timedelta(days=1)
    if text in _WEEKDAYS:
        back = (today.weekday() - _WEEKDAYS.index(text)) % 7
        return today - _dt.timedelta(days=back)
    for fmt in _DATE_FORMATS:
        try:
            return _dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized day: {value!r}")


# --------------------------------------------------------------------------- storage

def reflections_dir(principal: str = OWNER) -> Path:
    return paths.principal_root(principal) / "reflections"


def path_for(principal: str, day: _dt.date) -> Path:
    return reflections_dir(principal) / f"{day.isoformat()}.md"


def _data_path(principal: str, day: _dt.date) -> Path:
    return reflections_dir(principal) / f"{day.isoformat()}.json"


def read(principal: str = OWNER, day: Optional[_dt.date] = None) -> Optional[dict[str, Any]]:
    """The saved reflection for a day, or ``None`` when there is none."""
    day = day or local_date()
    try:
        text = path_for(principal, day).read_text(encoding="utf-8")
    except OSError:
        return None
    data: dict[str, Any] = {}
    try:
        loaded = json.loads(_data_path(principal, day).read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        data = {}
    return {"date": day.isoformat(), "text": text, **data}


def headline(principal: str = OWNER, day: Optional[_dt.date] = None) -> str:
    """The one-line digest of a saved day, or ``""``."""
    saved = read(principal, day or local_date())
    return str((saved or {}).get("headline") or "")


# --------------------------------------------------------------------------- gathering

def _one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def gather_turns(principal: str, start: float, end: float, *,
                 limit: int = 800, keep: int = 40) -> dict[str, Any]:
    """What was asked and how much was said, across every session that day."""
    rows = archive.turns_between(principal, start=start, end=end, limit=limit)
    asked: list[str] = []
    replies = 0
    words = 0
    for row in rows:
        text = _one_line(row.get("content"))
        if not text:
            continue
        if row.get("role") == "user":
            asked.append(text[:240])
        elif row.get("role") == "assistant":
            replies += 1
            words += len(text.split())
    return {"count": len(rows), "replies": replies, "words": words,
            "asked": asked[-keep:]}


def gather_commits(folder: str, start: float, end: float, *,
                   limit: int = 80) -> list[str]:
    """Commits authored in the project folder during the window."""
    folder = str(folder or "").strip()
    if not folder or not Path(folder).is_dir():
        return []
    since = _dt.datetime.fromtimestamp(start, _tz()).isoformat()
    until = _dt.datetime.fromtimestamp(end, _tz()).isoformat()
    try:
        done = subprocess.run(
            ["git", "-C", folder, "log", f"--since={since}", f"--until={until}",
             "--no-merges", "--pretty=format:%h %s"],
            capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if done.returncode != 0:
        return []
    return [_one_line(line) for line in done.stdout.splitlines() if line.strip()][:limit]


def _media_titles(rows: Iterable[dict[str, Any]], keep: int) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for row in rows:
        title = _one_line(row.get("title") or row.get("url"))
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        out.append({"title": title[:200], "device": str(row.get("device") or "")})
        if len(out) >= keep:
            break
    return out


def gather_media(start: float, end: float, *, keep: int = 40) -> dict[str, Any]:
    """Everything played in the window — the store is shared, so any device."""
    try:
        from freeda_app.integrations import media_store

        rows = media_store.history(limit=max(50, keep * 4), since=start)
    except Exception:  # noqa: BLE001 - a broken store must not fail a reflection
        return {"music": [], "video": []}
    window = [r for r in rows if float(r.get("updated") or 0) < end]
    music = [r for r in window if str(r.get("kind") or "").lower() == "music"]
    video = [r for r in window
             if str(r.get("kind") or "").lower() in ("video", "movie")]
    return {"music": _media_titles(music, keep), "video": _media_titles(video, keep)}


def gather_memories(principal: str, start: float, end: float, *,
                    keep: int = 40, exclude: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Long-term items first written during the window."""
    skip = set(exclude or ())
    try:
        rows = mem.created_between(principal, start=start, end=end, limit=keep * 3)
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if row["id"] in skip or row.get("superseded_by"):
            continue
        if str(row.get("status") or "") in ("rejected", "stale"):
            continue
        if row.get("kind") not in ("lesson", "fact", "preference", "event"):
            continue
        text = _one_line(row.get("text"))
        if not text:
            continue
        out.append({"id": row["id"], "kind": row["kind"], "text": text[:240]})
        if len(out) >= keep:
            break
    return out


def gather_tools(principal: str, start: float, end: float, *,
                 keep: int = 15) -> list[list[Any]]:
    """How often each tool ran that day."""
    try:
        calls = archive.tool_calls(principal)
    except Exception:  # noqa: BLE001
        return []
    counter: Counter[str] = Counter()
    for rows in calls.values():
        for row in rows:
            ts = float(row.get("ts") or 0)
            name = str(row.get("name") or "")
            if name and start <= ts < end:
                counter[name] += 1
    return [[name, count] for name, count in counter.most_common(keep)]


def gather_working(principal: str = OWNER, *, keep: int = 12) -> dict[str, list[str]]:
    """Open goals and open items across the principal's notebooks."""
    goals: list[str] = []
    open_items: list[str] = []
    try:
        directory = working.working_dir(principal)
        names = sorted(p for p in directory.glob("*.md") if p.is_file())
    except OSError:
        return {"goals": [], "open": []}
    for path in names:
        try:
            wf = working.parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in wf.in_section("Goal"):
            text = _one_line(entry.get("text"))
            if text:
                goals.append(text[:200])
        for entry in wf.in_section("Open items"):
            text = _one_line(entry.get("text"))
            if text:
                open_items.append(text[:200])
        if len(goals) >= keep and len(open_items) >= keep:
            break
    return {"goals": goals[-keep:], "open": open_items[-keep:]}


def project_folder() -> str:
    """The active code project folder, for the day's commits."""
    override = os.environ.get("FREEDA_REFLECTION_FOLDER", "").strip()
    if override:
        return override
    try:
        from freeda_app.runtime import code_backend

        return str(code_backend.folder() or "")
    except Exception:  # noqa: BLE001
        return ""


# --------------------------------------------------------------------------- composing

def build(principal: str = OWNER, day: Optional[_dt.date] = None, *,
          folder: str = "", now: Optional[float] = None,
          exclude_mem: Iterable[str] = ()) -> dict[str, Any]:
    """Collect one day's evidence into the structured reflection."""
    day = day or local_date(now)
    start, end = day_bounds(day)
    if not folder:
        folder = project_folder()
    turns = gather_turns(principal, start, end)
    commits = gather_commits(folder, start, end)
    media = gather_media(start, end)
    learned = gather_memories(principal, start, end, exclude=exclude_mem)
    tools = gather_tools(principal, start, end)
    notes = gather_working(principal)

    bits = [f"{turns['count']} turns"]
    if commits:
        bits.append(f"{len(commits)} commits")
    if media["music"]:
        bits.append(f"{len(media['music'])} listened")
    if media["video"]:
        bits.append(f"{len(media['video'])} watched")
    if tools:
        bits.append(f"top tool {tools[0][0]}")
    return {
        "date": day.isoformat(),
        "timezone": TIMEZONE,
        "generated": int(now if now is not None else time.time()),
        "folder": folder,
        "headline": " · ".join(bits),
        "turns": turns,
        "commits": commits,
        "learned": learned,
        "listened": media["music"],
        "watched": media["video"],
        "activities": tools,
        "working": notes,
    }


def _bullets(lines: Iterable[str]) -> str:
    return "\n".join(f"- {line}" for line in lines) if lines else "_Nothing recorded._"


def render(data: dict[str, Any]) -> str:
    """The day's reflection as Markdown."""
    day = str(data.get("date") or "")
    turns = data.get("turns") or {}
    parts = [f"# Daily reflection — {day} ({data.get('timezone') or TIMEZONE})",
             f"_{data.get('headline') or ''}_"]
    parts.append("## Done\n" + _bullets(
        [f"{_one_line(t)}" for t in (turns.get("asked") or [])]))
    parts.append(f"## Implemented\n" + _bullets(
        [f"`{c}`" if c and c.split(' ')[0].isalnum() else c
         for c in (data.get("commits") or [])]))
    parts.append("## Learned\n" + _bullets(
        [f"({row.get('kind')}) {_one_line(row.get('text'))}"
         for row in (data.get("learned") or [])]))
    parts.append("## Listened to\n" + _bullets(
        [f"{r.get('title')}" + (f" ({r['device']})" if r.get("device") else "")
         for r in (data.get("listened") or [])]))
    parts.append("## Watched\n" + _bullets(
        [f"{r.get('title')}" + (f" ({r['device']})" if r.get("device") else "")
         for r in (data.get("watched") or [])]))
    parts.append("## Activities\n" + _bullets(
        [f"{name} ×{count}" for name, count in (data.get("activities") or [])]))
    parts.append("## In progress\n" + _bullets(
        [_one_line(g) for g in ((data.get("working") or {}).get("goals") or [])]))
    parts.append("## Open\n" + _bullets(
        [_one_line(o) for o in ((data.get("working") or {}).get("open") or [])]))
    return "\n\n".join(parts).rstrip() + "\n"


def _store_memories(principal: str, day: _dt.date, data: dict[str, Any], *,
                    forget: Iterable[str] = ()) -> list[str]:
    """Write the day's digest and lessons to long-term memory."""
    old = [str(i) for i in (forget or ()) if i]
    if old:
        try:
            mem.forget(principal, ids=old, confirm=True)
        except Exception:  # noqa: BLE001
            pass
    source = f"reflection:{day.isoformat()}"
    ids: list[str] = []
    headline = _one_line(data.get("headline"))
    if headline:
        try:
            item = mem.remember(principal, kind="event",
                                text=f"{day.isoformat()} — {headline}",
                                source=source, explicit=True, note=source)
            ids.append(str(item.get("id") or ""))
        except Exception:  # noqa: BLE001
            pass
    for row in (data.get("learned") or [])[:12]:
        text = _one_line(row.get("text"))
        if not text:
            continue
        try:
            item = mem.remember(principal, kind="lesson", text=text,
                                source=source, explicit=True, note=source)
            ids.append(str(item.get("id") or ""))
        except Exception:  # noqa: BLE001
            continue
    return [i for i in ids if i]


def run(principal: str = OWNER, day: Optional[_dt.date] = None, *,
        folder: str = "", force: bool = False, now: Optional[float] = None
        ) -> dict[str, Any]:
    """Write the day's reflection (idempotent unless ``force``)."""
    if not enabled():
        return {"ok": False, "reason": "reflection is switched off"}
    when = day or local_date(now)
    existing = read(principal, when)
    if existing and not force:
        return {"ok": True, "date": when.isoformat(), "created": False, **existing}
    old_ids = (existing or {}).get("mem_ids") or []
    data = build(principal, when, folder=folder, now=now, exclude_mem=old_ids)
    text, _counts = redact.redact(render(data))
    data["mem_ids"] = _store_memories(principal, when, data,
                                      forget=old_ids if existing else ())
    paths.write_private(path_for(principal, when), text)
    paths.write_private(_data_path(principal, when),
                        json.dumps(data, indent=2, default=str))
    return {"ok": True, "date": when.isoformat(), "created": True,
            "mem_ids": data["mem_ids"], **data, "text": text}


def get(principal: str = OWNER, day: Optional[_dt.date] = None, *,
        generate: bool = True, folder: str = "") -> dict[str, Any]:
    """The saved reflection for a day, generating it on demand when missing."""
    when = day or local_date()
    saved = read(principal, when)
    if saved:
        return {"ok": True, "created": False, **saved}
    if not generate:
        return {"ok": False, "date": when.isoformat(), "reason": "not generated yet"}
    return run(principal, when, folder=folder)


def due(principal: str = OWNER, *, now: Optional[float] = None) -> bool:
    """True when today's scheduled reflection is owed and not yet written."""
    if not enabled():
        return False
    stamp = float(now if now is not None else time.time())
    local = _dt.datetime.fromtimestamp(stamp, _tz())
    if local.hour < scheduled_hour():
        return False
    return read(principal, local.date()) is None


def maybe_run(principal: str = OWNER, *, now: Optional[float] = None
              ) -> Optional[dict[str, Any]]:
    """Run the scheduled reflection when it is due, else ``None``."""
    if not due(principal, now=now):
        return None
    return run(principal, now=now)
