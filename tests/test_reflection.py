"""Daily self-reflection: one grounded, owner-only file per local day.

Evidence comes from state Freeda already keeps (the turn archive, the git log,
the shared media play history, memory and the working notebook), so the page can
be produced without a model call. Days are EAT (Africa/Nairobi, UTC+3).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import subprocess
import time

import pytest

from freeda_core import reflection


def _at(day: dt.date, hour: int) -> float:
    """An epoch exactly ``hour``:00 local (EAT) on ``day``."""
    return reflection.day_bounds(day)[0] + hour * 3600


# --------------------------------------------------------------------------- days

def test_parse_day_words_weekdays_and_dates():
    now = _at(dt.date(2026, 11, 23), 9)          # a Monday, 09:00 EAT
    today = dt.date(2026, 11, 23)
    assert reflection.parse_day("", now=now) == today
    assert reflection.parse_day("today", now=now) == today
    assert reflection.parse_day("yesterday", now=now) == dt.date(2026, 11, 22)
    assert reflection.parse_day("2026-11-20", now=now) == dt.date(2026, 11, 20)
    assert reflection.parse_day("20/11/2026", now=now) == dt.date(2026, 11, 20)
    # The most recent Friday, and today's own weekday, both resolve.
    assert reflection.parse_day("friday", now=now) == dt.date(2026, 11, 20)
    assert reflection.parse_day("monday", now=now) == today
    with pytest.raises(ValueError):
        reflection.parse_day("someday", now=now)


def test_day_bounds_cover_the_local_day_in_eat():
    start, end = reflection.day_bounds(dt.date(2026, 11, 23))
    assert end - start == 86_400
    utc = dt.datetime.fromtimestamp(start, dt.timezone.utc)
    assert utc == dt.datetime(2026, 11, 22, 21, 0, tzinfo=dt.timezone.utc)


# --------------------------------------------------------------------------- storage

def test_run_writes_a_day_and_is_idempotent(freeda_home):
    day = dt.date(2026, 11, 20)
    first = reflection.run("owner", day)
    assert first["ok"] is True and first["created"] is True

    path = reflection.path_for("owner", day)
    assert path.exists()
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert reflection.headline("owner", day)

    assert reflection.run("owner", day)["created"] is False
    assert reflection.run("owner", day, force=True)["created"] is True


def test_the_page_carries_every_day_section(freeda_home):
    text = reflection.run("owner", dt.date(2026, 11, 20))["text"]
    for heading in ("# Daily reflection", "## Done", "## Implemented",
                    "## Learned", "## Listened to", "## Watched",
                    "## Activities", "## In progress", "## Open"):
        assert heading in text


def test_get_generates_a_missing_day_on_demand(freeda_home):
    day = dt.date(2026, 11, 19)
    assert reflection.read("owner", day) is None
    result = reflection.get("owner", day)
    assert result["ok"] is True
    assert "# Daily reflection — 2026-11-19" in result["text"]
    assert reflection.get("owner", day)["created"] is False


# --------------------------------------------------------------------------- gathering

def test_gather_commits_reads_the_days_log(tmp_path):
    repo = tmp_path / "proj"
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e",
           "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e"}
    stamp = dt.datetime.fromtimestamp(time.time()).isoformat()
    env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = stamp
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, env=env)
    (repo / "a.txt").write_text("hi", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", "Add the thing"],
                   cwd=repo, check=True, env=env)

    today = reflection.local_date()
    start, end = reflection.day_bounds(today)
    commits = reflection.gather_commits(str(repo), start, end)
    assert len(commits) == 1 and commits[0].endswith("Add the thing")
    # Nothing is read from a folder that is not there.
    assert reflection.gather_commits(str(tmp_path / "nope"), start, end) == []


def test_gather_media_reports_every_devices_plays(tmp_path, monkeypatch):
    from freeda_app.integrations import media_store

    monkeypatch.setattr(media_store, "PATH", tmp_path / "freeda_media.json")
    now = time.time()
    media_store.record_progress("https://x/song", sec=60, duration=200,
                                kind="music", device="phone", title="Phases")
    media_store.record_progress("https://x/film", sec=600, duration=5400,
                                kind="movie", device="tv", title="Judgment Day")

    data = reflection.gather_media(now - 3600, now + 60)
    assert [m["title"] for m in data["music"]] == ["Phases"]
    assert data["music"][0]["device"] == "phone"
    assert [m["title"] for m in data["video"]] == ["Judgment Day"]
    # A window that ends before the plays stays empty.
    assert reflection.gather_media(now - 7200, now - 3600) == {"music": [], "video": []}


def test_learned_items_and_the_day_event_reach_memory(freeda_home):
    from freeda_core import mem

    day = reflection.local_date()
    start, end = reflection.day_bounds(day)
    mem.remember("owner", kind="fact", text="the staging port is 18800",
                 explicit=True)

    result = reflection.run("owner", day)
    assert "the staging port is 18800" in result["text"]
    stored = {i["kind"] for i in
              mem.created_between("owner", start=start, end=end, limit=50)}
    assert "event" in stored and "lesson" in stored


# --------------------------------------------------------------------------- scheduling

def test_due_is_false_before_the_hour_and_true_after(freeda_home):
    day = dt.date(2026, 11, 23)
    early = _at(day, 9)
    late = _at(day, reflection.scheduled_hour())
    assert reflection.due("owner", now=early) is False
    assert reflection.due("owner", now=late) is True
    reflection.run("owner", day)
    assert reflection.due("owner", now=late) is False
    assert reflection.maybe_run("owner", now=early) is None


# --------------------------------------------------------------------------- tools

def _text(result) -> str:
    return "".join(block.get("text", "") for block in result.content
                   if isinstance(block, dict))


def test_reflection_tools_are_owner_only(freeda_home):
    from freeda_app.tools import reflection_tools
    from freeda_core import access

    owner = asyncio.run(reflection_tools.ReflectionGetTool().execute("1", {}))
    assert not owner.is_error
    assert "# Daily reflection" in _text(owner)

    guest = access.Principal(id="bryan", name="Bryan", kind="human",
                             role="partner", surface="telegram")
    with access.use(guest):
        denied = asyncio.run(reflection_tools.ReflectionGetTool().execute("1", {}))
    assert denied.is_error
    assert "private to the owner" in _text(denied)
