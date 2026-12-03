"""Tests for the unified session store (W5 task 1, first slice).

The store is behind ``FREEDA_SESSIONS_V2`` (default off) and nothing reads it
yet, so these tests cover the table and accessors only.
"""
from __future__ import annotations

import pytest

from freeda_core import sessions_store, session_model


def test_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv("FREEDA_SESSIONS_V2", raising=False)
    assert sessions_store.enabled() is False
    monkeypatch.setenv("FREEDA_SESSIONS_V2", "1")
    assert sessions_store.enabled() is True
    monkeypatch.setenv("FREEDA_SESSIONS_V2", "off")
    assert sessions_store.enabled() is False


def test_put_and_get_round_trip(freeda_home):
    rec = sessions_store.put("owner", {"id": "chat-1", "kind": "chat",
                                       "title": "Hello", "updated": 100})
    assert rec["id"] == "chat-1"
    assert rec["principal"] == "owner"
    assert rec["visibility"] == "workspace"

    got = sessions_store.get("owner", "chat-1")
    assert got is not None
    assert got["title"] == "Hello"
    # Phase 3 fields are filled by the defaults.
    assert got["segments"] == []
    assert got["pinned"] == {"decisions": [], "constraints": []}
    # W5 extras exist.
    for field in sessions_store.EXTRA_FIELDS:
        assert field in got
    assert got["entities"] == []


def test_put_is_an_upsert(freeda_home):
    sessions_store.put("owner", {"id": "s1", "title": "old", "updated": 1})
    sessions_store.put("owner", {"id": "s1", "title": "new", "updated": 2})
    assert sessions_store.count("owner") == 1
    assert sessions_store.get("owner", "s1")["title"] == "new"


def test_project_record_keeps_backend_map(freeda_home):
    native = {"backends": {"opencode": {"session": "ses_x", "cwd": "/tmp/p"}}}
    sessions_store.put("owner", {"id": "c-1", "kind": "project",
                                 "project": "/tmp/p", "native": native})
    got = sessions_store.get("owner", "c-1")
    assert got["kind"] == "project"
    assert got["project"] == "/tmp/p"
    assert got["native"] == native


def test_all_orders_newest_first_and_delete(freeda_home):
    sessions_store.put("owner", {"id": "a", "updated": 10})
    sessions_store.put("owner", {"id": "b", "updated": 30})
    sessions_store.put("owner", {"id": "c", "updated": 20})
    ids = [r["id"] for r in sessions_store.all("owner")]
    assert ids == ["b", "c", "a"]
    assert sessions_store.delete("owner", "b") is True
    assert sessions_store.delete("owner", "b") is False
    assert sessions_store.count("owner") == 2


def test_put_requires_an_id(freeda_home):
    with pytest.raises(ValueError):
        sessions_store.put("owner", {"title": "no id"})


def test_principal_isolation(freeda_home):
    sessions_store.put("owner", {"id": "owner-chat", "updated": 1})
    assert sessions_store.store_path("owner") != sessions_store.store_path("guest")
    assert sessions_store.all("guest") == []
    assert sessions_store.count("guest") == 0
    # The owner row is visible only in the owner's store.
    assert [r["id"] for r in sessions_store.all("owner")] == ["owner-chat"]


def test_normalize_applies_kind_and_visibility(monkeypatch):
    internal = sessions_store.normalize({"id": "x", "kind": "internal"})
    assert internal["visibility"] == "hidden"
    project = sessions_store.normalize({"id": "y", "project": "/p"})
    assert project["kind"] == session_model.KIND_PROJECT
    assert project["visibility"] == "workspace"
    assert project["principal"] == "owner"