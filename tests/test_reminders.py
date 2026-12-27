"""The owner's reminders store and the ``reminders`` tool."""
from __future__ import annotations

import os
import stat
import types

import pytest

from freeda_app.tools import reminders_tools
from freeda_core import access, reminders as store

OWNER = access.OWNER_LOCAL
PARTNER = types.SimpleNamespace(role="partner")
NOW = 1_800_000_000


@pytest.fixture
def rem_path(tmp_path, monkeypatch):
    path = tmp_path / "reminders.json"
    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(path))
    return path


def test_add_list_due(rem_path):
    a = store.add(OWNER, "Later", NOW + 7200, now=NOW)
    b = store.add(OWNER, "Sooner", NOW + 60, now=NOW)
    rows = store.items()
    assert [r["id"] for r in rows] == [b["id"], a["id"]]  # soonest first
    assert store.due_count() == 2
    overdue = store.due(now=NOW + 3600)
    assert [r["id"] for r in overdue] == [b["id"]]


def test_a_reminder_block_defaults_to_fifteen_and_floors(rem_path):
    item = store.add(OWNER, "Pill", NOW + 60, now=NOW)
    assert item["duration_minutes"] == 15
    short = store.add(OWNER, "Tiny", NOW + 120, duration_minutes=5, now=NOW)
    assert short["duration_minutes"] == 15
    edited = store.edit(OWNER, item["id"], duration_minutes=30)
    assert edited["duration_minutes"] == 30


def test_file_is_private(rem_path):
    store.add(OWNER, "x", NOW + 60, now=NOW)
    assert stat.S_IMODE(os.stat(rem_path).st_mode) == 0o600


def test_done_snooze_edit_delete(rem_path):
    item = store.add(OWNER, "Pay rent", NOW + 60, now=NOW)
    assert store.set_done(OWNER, item["id"]) is True
    assert store.due_count() == 0
    updated = store.snooze(OWNER, item["id"], 30, now=NOW)
    assert updated["due"] == NOW + 1800 and updated["done"] is False
    store.edit(OWNER, item["id"], text="Pay rent now")
    assert next(r for r in store.items() if r["id"] == item["id"])["text"] == "Pay rent now"
    assert store.delete(OWNER, item["id"]) is True
    assert store.items() == []


def test_empty_text_and_bad_due_refused(rem_path):
    with pytest.raises(ValueError):
        store.add(OWNER, "  ", NOW + 60, now=NOW)
    with pytest.raises(ValueError):
        store.add(OWNER, "x", "not-a-time", now=NOW)


def test_non_owner_cannot_mutate(rem_path):
    with pytest.raises(PermissionError):
        store.add(PARTNER, "nope", NOW + 60, now=NOW)


def test_tool_round_trip(rem_path):
    added = reminders_tools.RemindersTool._run(
        "add", {"action": "add", "text": "Standup", "in_minutes": 30})
    assert added.is_error is False
    rows = store.items()
    assert len(rows) == 1 and rows[0]["text"] == "Standup"

    listing = reminders_tools.RemindersTool._run("list", {"action": "list"})
    assert "Standup" in listing.content[0]["text"]

    assert reminders_tools.RemindersTool._run(
        "done", {"action": "done", "id": rows[0]["id"]}).is_error is False
    assert store.due_count() == 0
    assert reminders_tools.RemindersTool._run(
        "delete", {"action": "delete", "id": rows[0]["id"]}).is_error is False
    assert store.items() == []