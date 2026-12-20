"""The owner's calendar store, its tool, and the tool's mode placement."""
from __future__ import annotations

import os
import stat
import types
from datetime import datetime

import pytest

from freeda_app.cli import agent
from freeda_app.tools import calendar_tools
from freeda_core import access, calendar as store, reminders, tasks

OWNER = access.OWNER_LOCAL
PARTNER = types.SimpleNamespace(role="partner")
DAY = 86_400
NOON = int(datetime(2026, 12, 5, 12, 0).timestamp())


@pytest.fixture
def cal_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))
    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    return tmp_path


def _tool(action, **args):
    return calendar_tools.CalendarTool._run(action, {"action": action, **args})


def _text(result):
    return result.content[0]["text"]


def test_line_shows_the_day_only_when_it_is_not_today():
    import time

    far = int(time.time()) + 3 * DAY
    line = calendar_tools._line({"kind": "event", "title": "Later", "start": far,
                                 "end": far + 3600, "all_day": False, "detail": ""})
    assert time.strftime("%a %d %b", time.localtime(far)) in line
    today = int(time.time()) + 3600
    line_today = calendar_tools._line({"kind": "event", "title": "Soon", "start": today,
                                       "end": today + 600, "all_day": False, "detail": ""})
    assert time.strftime("%a %d %b", time.localtime(today)) not in line_today


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------
def test_add_defaults_and_private_file(cal_paths):
    event = store.add(OWNER, "Architecture sync", NOON)
    assert event["id"].startswith("e_")
    assert event["end"] == NOON + 3600        # default duration
    assert event["all_day"] is False
    assert stat.S_IMODE(os.stat(cal_paths / "calendar.json").st_mode) == 0o600


def test_all_day_and_duration(cal_paths):
    whole = store.add(OWNER, "Offsite", NOON, all_day=True)
    assert whole["end"] == NOON + DAY
    half = store.add(OWNER, "Standup", NOON, duration_minutes=15)
    assert half["end"] == NOON + 900


def test_empty_title_and_bad_times_refused(cal_paths):
    with pytest.raises(ValueError):
        store.add(OWNER, "   ", NOON)
    with pytest.raises(ValueError):
        store.add(OWNER, "x", NOON, end=NOON)          # end must be after start
    with pytest.raises(ValueError):
        store.add(OWNER, "x", "not-a-time")


def test_non_owner_cannot_mutate(cal_paths):
    with pytest.raises(PermissionError):
        store.add(PARTNER, "nope", NOON)


def test_edit_keeps_the_duration_when_only_start_moves(cal_paths):
    event = store.add(OWNER, "Sync", NOON, duration_minutes=45)
    moved = store.edit(OWNER, event["id"], start=NOON + DAY)
    assert moved["start"] == NOON + DAY
    assert moved["end"] == NOON + DAY + 2700


def test_items_overlap_and_delete(cal_paths):
    early = store.add(OWNER, "Early", NOON, duration_minutes=60)
    late = store.add(OWNER, "Late", NOON + 3 * 3600, duration_minutes=60)
    assert [e["id"] for e in store.items(start=NOON + 1800, end=NOON + 5400)] == [early["id"]]
    assert [e["id"] for e in store.items(start=NOON, end=NOON + DAY)] == [early["id"], late["id"]]
    assert store.delete(OWNER, late["id"]) is True
    assert store.delete(OWNER, "e_missing") is False
    assert [e["id"] for e in store.items()] == [early["id"]]


# ---------------------------------------------------------------------------
# Agenda reuses reminders and task deadlines
# ---------------------------------------------------------------------------
def test_agenda_merges_events_reminders_and_open_tasks(cal_paths):
    store.add(OWNER, "Sync", NOON, duration_minutes=30)
    reminders.add(OWNER, "Call the bank", NOON + 3600)
    tasks.add(OWNER, "Review PR", due=NOON + 7200)
    done = tasks.add(OWNER, "Old thing", due=NOON + 900, now=NOON)
    tasks.complete(OWNER, done["id"], at=NOON)

    rows = store.agenda(NOON - 3600, NOON + DAY)
    assert [r["kind"] for r in rows] == ["event", "reminder", "task"]
    assert [r["title"] for r in rows] == ["Sync", "Call the bank", "Review PR"]
    # A task reads like a meeting: cadence · owner, with a 15-minute block.
    assert rows[2]["detail"] == "once · me"
    assert rows[2]["duration_minutes"] == 15
    assert rows[2]["end"] == rows[2]["start"] + 15 * 60
    # Reminders get a block too (their default is 15 minutes).
    assert rows[1]["duration_minutes"] == 15
    assert rows[1]["end"] == rows[1]["start"] + 15 * 60


def test_a_task_block_is_floored_at_fifteen_minutes(cal_paths):
    reminder = reminders.add(OWNER, "Short", NOON, duration_minutes=5)
    task = tasks.add(OWNER, "Tiny", due=NOON, duration_minutes=5)
    assert reminder["duration_minutes"] == 15        # stored floored
    assert task["duration_minutes"] == 15
    rows = store.agenda(NOON - 60, NOON + 60)
    for row in rows:
        assert row["end"] == row["start"] + 15 * 60


def test_task_detail_shows_cadence_goal_note_and_owner(cal_paths):
    goal = tasks.add_goal(OWNER, "Ship v2")
    tasks.add(OWNER, "Review PR", due=NOON, cadence="weekly", goal=goal["id"],
              notes="with the team", assignee="freeda")
    row = store.agenda(NOON - 60, NOON + 60)[0]
    assert row["kind"] == "task"
    assert row["detail"] == "weekly · Ship v2 · with the team · freeda"


def test_agenda_can_skip_the_other_stores(cal_paths):
    store.add(OWNER, "Sync", NOON)
    reminders.add(OWNER, "Call the bank", NOON)
    rows = store.agenda(NOON - 60, NOON + 60, include_reminders=False,
                        include_tasks=False)
    assert [r["kind"] for r in rows] == ["event"]


def test_summary_counts_today(cal_paths):
    start, _ = store.day_bounds(NOON)
    noon = start + 12 * 3600
    store.add(OWNER, "Sync", noon)
    reminders.add(OWNER, "Bank", noon + 3600)
    counts = store.summary(now=noon)
    assert counts == {"today": 2, "events": 1, "reminders": 1, "tasks": 0}


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------
def test_tool_add_and_day_list(cal_paths):
    added = _tool("add", title="Architecture sync", start=NOON, duration_minutes=30,
                  location="Google Meet")
    assert added.is_error is False and "Event e_" in _text(added)

    listing = _text(_tool("list", date="2026-12-05"))
    assert "Architecture sync" in listing and "1 event(s)" in listing
    assert "Google Meet" in listing


def test_tool_list_shows_reminders_and_tasks(cal_paths):
    reminders.add(OWNER, "Call the bank", NOON)
    tasks.add(OWNER, "Review PR", due=NOON, now=NOON)
    listing = _text(_tool("list", date="2026-12-05"))
    assert "[Reminder] Call the bank" in listing
    assert "[Task] Review PR" in listing


def test_tool_edit_and_delete(cal_paths):
    event = store.add(OWNER, "Sync", NOON)
    assert "Updated event" in _text(_tool("edit", id=event["id"], title="Sync v2",
                                          duration_minutes=15))
    assert store.items()[0]["end"] == NOON + 900
    assert _text(_tool("delete", id=event["id"])).startswith("Deleted event")
    assert _text(_tool("delete", id=event["id"])).startswith("No event")


def test_tool_errors(cal_paths):
    import asyncio

    tool = calendar_tools.CalendarTool()

    def run(action, **args):
        return asyncio.run(tool.execute("c1", {"action": action, **args}))

    assert run("add", title="").is_error is True
    assert run("add", title="x").is_error is True       # no start
    assert run("edit", id="e_nope").is_error is True


# ---------------------------------------------------------------------------
# Modes: reminders everywhere a write tool can run; calendar in the act modes
# ---------------------------------------------------------------------------
def test_reminders_and_calendar_mode_placement(monkeypatch):
    found, modules, _skipped = agent.discover_tools()

    def names(mode):
        tools, _left = agent.select_tools(found, modules, mode=mode)
        return {t.name for t in tools}

    for mode in ("chat", "plan", "voice", "work", "terminal"):
        assert "reminders" in names(mode), mode
        assert "calendar" in names(mode), mode

    # Read-only, tool-less and code-backend modes must not offer either writer.
    for mode in ("research", "review", "guest", "ambient", "code"):
        assert "reminders" not in names(mode), mode
        assert "calendar" not in names(mode), mode


# ---------------------------------------------------------------------------
# Ended events drop off the Home Calendar & Meetings widget (hidden, not deleted)
# ---------------------------------------------------------------------------
def test_calendar_event_over_helper():
    from freeda_app.surfaces import workspace

    now = 1_000
    assert workspace._calendar_event_over(
        {"kind": "event", "start": 900, "end": 999}, now) is True       # ended
    assert workspace._calendar_event_over(
        {"kind": "event", "start": 900, "end": 1000}, now) is True      # ends now
    assert workspace._calendar_event_over(
        {"kind": "event", "start": 900, "end": 1100}, now) is False     # in progress
    assert workspace._calendar_event_over(
        {"kind": "outlook", "start": 900, "end": 999}, now) is True     # external event
    assert workspace._calendar_event_over(
        {"kind": "reminder", "start": 900, "end": 0}, now) is False     # no end
    assert workspace._calendar_event_over(
        {"kind": "task", "start": 900, "end": None}, now) is False


def test_home_calendar_hides_an_ended_event(monkeypatch):
    import time as _time

    from freeda_app.surfaces import workspace
    from freeda_core import calendar as store

    now = 1_760_000_000
    monkeypatch.setattr(_time, "time", lambda: now)
    monkeypatch.setattr(store, "today", lambda now_=None: [
        {"kind": "event", "id": "e-ended", "title": "Finished standup",
         "start": now - 3600, "end": now - 60, "all_day": False, "detail": "", "notes": ""},
        {"kind": "event", "id": "e-live", "title": "Board pack review",
         "start": now - 600, "end": now + 600, "all_day": False, "detail": "", "notes": ""},
        {"kind": "event", "id": "e-next", "title": "Partner call",
         "start": now + 3600, "end": now + 5400, "all_day": False, "detail": "", "notes": ""},
        {"kind": "reminder", "id": "r1", "title": "Take the pill",
         "start": now, "end": None, "all_day": False, "detail": "", "notes": ""},
    ])
    monkeypatch.setattr(workspace, "_outlook_calendar_state",
                        lambda: {"rows": [], "refresh": "0"})
    monkeypatch.setattr(workspace, "_google_calendar_state",
                        lambda: {"rows": [], "refresh": "0"})

    out = workspace._calendar_html()
    assert "Finished standup" not in out["rows"]        # over -> hidden
    assert "Board pack review" in out["rows"]           # in progress -> kept
    assert "Partner call" in out["rows"]                # upcoming -> kept
    assert "Take the pill" in out["rows"]               # reminder -> kept
    assert out["badge"] == "3 today"