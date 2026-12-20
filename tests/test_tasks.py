"""The owner's task planner store and the ``task_planner`` tool."""
from __future__ import annotations

import os
import stat
import types
from datetime import datetime

import pytest

from freeda_app.tools import task_planner_tools
from freeda_core import access, tasks as store

OWNER = access.OWNER_LOCAL
PARTNER = types.SimpleNamespace(role="partner")
NOW = 1_800_000_000
DAY = 86_400


@pytest.fixture
def task_path(tmp_path, monkeypatch):
    path = tmp_path / "tasks.json"
    monkeypatch.setenv("FREEDA_TASKS_PATH", str(path))
    return path


def _tool(action, **args):
    return task_planner_tools.TaskPlannerTool._run(action, {"action": action, **args})


def _text(result):
    return result.content[0]["text"]


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------
def test_add_defaults_and_private_file(task_path):
    task = store.add(OWNER, "Write the report", now=NOW)
    assert task["id"].startswith("t_") and task["assignee"] == "me"
    assert task["cadence"] == "once" and task["status"] == "open" and task["due"] is None
    assert stat.S_IMODE(os.stat(task_path).st_mode) == 0o600


def test_a_task_block_defaults_to_fifteen_and_floors(task_path):
    task = store.add(OWNER, "Write the report", now=NOW)
    assert task["duration_minutes"] == 15
    short = store.add(OWNER, "Tiny", duration_minutes=5, now=NOW)
    assert short["duration_minutes"] == 15
    longer = store.add(OWNER, "Workshop", duration_minutes=45, now=NOW)
    assert longer["duration_minutes"] == 45
    edited = store.edit(OWNER, longer["id"], duration_minutes=10)
    assert edited["duration_minutes"] == 15


def test_empty_title_and_bad_due_refused(task_path):
    with pytest.raises(ValueError):
        store.add(OWNER, "   ", now=NOW)
    with pytest.raises(ValueError):
        store.add(OWNER, "x", due="not-a-time", now=NOW)


def test_non_owner_cannot_mutate(task_path):
    with pytest.raises(PermissionError):
        store.add(PARTNER, "nope", now=NOW)
    with pytest.raises(PermissionError):
        store.add_goal(PARTNER, "nope", now=NOW)


def test_one_off_complete_and_reopen(task_path):
    task = store.add(OWNER, "File taxes", due=NOW + 3600, now=NOW)
    done = store.complete(OWNER, task["id"], at=NOW + 60)
    assert done["status"] == "done" and done["completions"] == 1
    assert [t["id"] for t in store.items(include_done=False)] == []
    back = store.reopen(OWNER, task["id"], now=NOW + 120)
    assert back["status"] == "open" and back["done_at"] is None


def test_daily_task_rolls_to_the_next_day(task_path):
    task = store.add(OWNER, "Standup", cadence="daily", due=NOW, now=NOW)
    rolled = store.complete(OWNER, task["id"], at=NOW)
    assert rolled["status"] == "open"          # recurring stays open
    assert rolled["due"] == NOW + DAY
    assert rolled["completions"] == 1


def test_weekly_task_rolls_seven_days(task_path):
    task = store.add(OWNER, "Weekly review", cadence="weekly", due=NOW, now=NOW)
    rolled = store.complete(OWNER, task["id"], at=NOW)
    assert rolled["due"] == NOW + 7 * DAY


def test_monthly_task_clamps_to_the_month_end(task_path):
    # 31 Jan 2026 09:00 -> 28 Feb 2026 09:00 (2026 is not a leap year).
    jan = int(datetime(2026, 1, 31, 9, 0).timestamp())
    feb = int(datetime(2026, 2, 28, 9, 0).timestamp())
    task = store.add(OWNER, "Invoice run", cadence="monthly", due=jan, now=jan)
    rolled = store.complete(OWNER, task["id"], at=jan)
    assert rolled["due"] == feb


def test_a_stale_recurring_task_never_rolls_into_the_past(task_path):
    task = store.add(OWNER, "Backup", cadence="daily", due=NOW, now=NOW)
    # Completed two months later: the next occurrence must be in the future.
    at = NOW + 60 * DAY
    rolled = store.complete(OWNER, task["id"], at=at)
    assert rolled["due"] > at


def test_assign_edit_and_delete(task_path):
    task = store.add(OWNER, "Check logs", now=NOW)
    assert store.assign(OWNER, task["id"], "freeda")["assignee"] == "freeda"
    edited = store.edit(OWNER, task["id"], title="Check the logs", priority="high",
                        project="infra", now=NOW + 5)
    assert edited["title"] == "Check the logs" and edited["priority"] == "high"
    assert store.delete(OWNER, task["id"]) is True
    assert store.items() == []
    assert store.delete(OWNER, "t_missing") is False


def test_groups_and_summary(task_path):
    task = store.add(OWNER, "Mine", due=NOW - 60, now=NOW)
    store.add(OWNER, "Hers", assignee="freeda", due=NOW + 3600, now=NOW)
    groups = store.groups()
    assert [t["id"] for t in groups["me"]] == [task["id"]]
    assert len(groups["freeda"]) == 1
    counts = store.summary(now=NOW)
    assert counts == {"all": 2, "open": 2, "freeda": 1, "me": 1, "overdue": 1, "goals": 0}
    assert [t["id"] for t in store.due(now=NOW)] == [task["id"]]


# ---------------------------------------------------------------------------
# Goals
# ---------------------------------------------------------------------------
def test_goal_lifecycle_and_progress(task_path):
    goal = store.add_goal(OWNER, "Ship v2", kind="product", due=NOW + 30 * DAY, now=NOW)
    a = store.add(OWNER, "Design", goal=goal["id"], now=NOW)
    store.add(OWNER, "Build", goal=goal["id"], now=NOW)
    store.complete(OWNER, a["id"], at=NOW)
    rows = store.goals()
    assert rows[0]["id"] == goal["id"] and rows[0]["total"] == 2 and rows[0]["done"] == 1
    assert rows[0]["progress"] == 0.5


def test_task_links_by_goal_title_and_unlinks_on_delete(task_path):
    goal = store.add_goal(OWNER, "Launch the beta", now=NOW)
    task = store.add(OWNER, "Write notes", goal="launch the beta", now=NOW)
    assert task["goal_id"] == goal["id"]
    assert store.delete_goal(OWNER, goal["id"]) is True
    kept = store.items()[0]
    assert kept["goal_id"] == "" and kept["title"] == "Write notes"
    assert store.delete_goal(OWNER, goal["id"]) is False


def test_edit_goal(task_path):
    goal = store.add_goal(OWNER, "Groceries", kind="personal", now=NOW)
    edited = store.edit_goal(OWNER, goal["id"], title="Weekly groceries",
                             kind="project", status="done", now=NOW + 1)
    assert edited["title"] == "Weekly groceries" and edited["status"] == "done"


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------
def test_tool_add_and_list(task_path):
    added = _tool("add", title="Review PR #93", assignee="freeda", cadence="daily",
                  in_hours=2)
    assert added.is_error is False and "freeda" in _text(added)

    listing = _tool("list")
    text = _text(listing)
    assert "Review PR #93" in text and "1 open (1 Freeda / 0 me)" in text


def test_tool_done_rolls_a_recurring_task(task_path):
    store.add(OWNER, "Standup", cadence="daily", due=NOW, now=NOW)
    tid = store.items()[0]["id"]
    said = _text(_tool("done", id=tid))
    assert "next due" in said
    assert store.items()[0]["status"] == "open"


def test_tool_rejects_missing_title_and_unknown_id(task_path):
    import asyncio

    tool = task_planner_tools.TaskPlannerTool()

    def run(action, **args):
        return asyncio.run(tool.execute("c1", {"action": action, **args}))

    assert run("add", title="").is_error is True
    assert run("edit", id="t_nope").is_error is True
    assert run("done", id="t_nope").is_error is True


def test_tool_goals_round_trip(task_path):
    assert _text(_tool("add_goal", title="Ship v2", kind="product", in_days=30)).startswith("Goal g_")
    said = _text(_tool("goals"))
    assert "Ship v2" in said and "(product)" in said
    gid = store.goals()[0]["id"]
    assert _text(_tool("delete_goal", id=gid)).startswith("Deleted goal")
    assert _tool("goals").content[0]["text"] == "No goals yet."


def test_tool_assign_and_delete(task_path):
    task = store.add(OWNER, "Ping infra", now=NOW)
    assert "assigned to freeda" in _text(_tool("assign", id=task["id"], assignee="freeda"))
    assert _text(_tool("delete", id=task["id"])).startswith("Deleted task")
    assert _text(_tool("delete", id=task["id"])).startswith("No task")