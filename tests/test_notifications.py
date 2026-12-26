"""The owner's notifications store and the ``notifications`` tool."""
from __future__ import annotations

import os
import stat
import types

import pytest

from freeda_app.tools import notifications_tools
from freeda_core import access, notifications as store

OWNER = access.OWNER_LOCAL
PARTNER = types.SimpleNamespace(role="partner")


@pytest.fixture
def notif_path(tmp_path, monkeypatch):
    path = tmp_path / "notifications.json"
    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(path))
    return path


def test_add_list_and_unread(notif_path):
    first = store.add(OWNER, "Career briefing ready", "5 new matches",
                      level="success", source="Career", now=1000)
    second = store.add(OWNER, "Approval needed", "2 actions queued",
                       level="warning", now=2000)
    rows = store.items()
    assert [row["id"] for row in rows] == [second["id"], first["id"]]  # newest first
    assert store.unread_count() == 2
    assert rows[0]["level"] == "warning"


def test_file_is_private(notif_path):
    store.add(OWNER, "x")
    assert stat.S_IMODE(os.stat(notif_path).st_mode) == 0o600


def test_edit_mark_read_delete_clear(notif_path):
    item = store.add(OWNER, "Old", "body")
    store.edit(OWNER, item["id"], title="New", body="changed", level="critical")
    got = next(row for row in store.items() if row["id"] == item["id"])
    assert (got["title"], got["body"], got["level"]) == ("New", "changed", "critical")
    assert store.mark_read(OWNER, item["id"]) is True
    assert store.unread_count() == 0
    assert store.delete(OWNER, item["id"]) is True
    assert store.items() == []
    store.add(OWNER, "a")
    store.add(OWNER, "b")
    assert store.clear(OWNER) == 2
    assert store.items() == []


def test_empty_title_refused(notif_path):
    with pytest.raises(ValueError):
        store.add(OWNER, "   ")


def test_non_owner_cannot_mutate(notif_path):
    with pytest.raises(PermissionError):
        store.add(PARTNER, "nope")


def test_mark_all_read(notif_path):
    store.add(OWNER, "a")
    store.add(OWNER, "b")
    assert store.unread_count() == 2
    assert store.mark_all_read(OWNER) == 2
    assert store.unread_count() == 0
    assert store.mark_all_read(OWNER) == 0


def test_tool_round_trip(notif_path):
    added = notifications_tools.NotificationsTool._run(
        "add", {"action": "add", "title": "Hello", "body": "world", "level": "info"})
    assert added.is_error is False
    rows = store.items()
    assert len(rows) == 1 and rows[0]["title"] == "Hello"

    listing = notifications_tools.NotificationsTool._run("list", {"action": "list"})
    assert "Hello" in listing.content[0]["text"]

    deleted = notifications_tools.NotificationsTool._run(
        "delete", {"action": "delete", "id": rows[0]["id"]})
    assert deleted.is_error is False
    assert store.items() == []


def test_target_round_trips_and_is_optional(notif_path):
    plain = store.add(OWNER, "No target")
    assert plain["target"] == ""

    item = store.add(OWNER, "Scan", "body", source="ihsan",
                     target={"widget": "ihsan-scans", "mail_id": "gmail:1"})
    assert item["target"] == {"widget": "ihsan-scans", "mail_id": "gmail:1"}
    got = next(row for row in store.items() if row["id"] == item["id"])
    assert got["target"]["widget"] == "ihsan-scans"

    store.edit(OWNER, item["id"], target={"widget": "ihsan-risk"})
    got = next(row for row in store.items() if row["id"] == item["id"])
    assert got["target"] == {"widget": "ihsan-risk"}