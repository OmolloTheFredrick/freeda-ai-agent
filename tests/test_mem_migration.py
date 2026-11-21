"""M2: one-release migration from the legacy aimemory database into ``mem``."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from freeda_core import mem

_SCHEMA = """
CREATE TABLE memories (
  id INTEGER PRIMARY KEY, content TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]',
  source TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
"""


def _aimemory(tmp_path: Path, rows) -> Path:
    path = tmp_path / "aimemory.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(_SCHEMA)
    for content, tags, source, created in rows:
        conn.execute(
            "INSERT INTO memories(content, tags, source, created_at, updated_at) "
            "VALUES(?,?,?,?,?)", (content, tags, source, created, created))
    conn.commit()
    conn.close()
    return path


def test_migration_copies_rows_as_active_facts(freeda_home, tmp_path):
    path = _aimemory(tmp_path, [
        ("Fred likes Python", '["preference"]', "freeda", "2026-10-26T17:43:07+00:00"),
        ("Freeda is built in Python", '["fact"]', "freeda", "2026-10-28T22:25:25+00:00"),
    ])
    result = mem.migrate_aimemory("owner", db_path=path)
    assert result["migrated"] == 2 and result["skipped"] == 0
    prefs = mem.search("owner", "Python", kinds=["preference"])
    assert prefs and prefs[0]["text"] == "Fred likes Python"
    assert prefs[0]["status"] == "active"


def test_migration_is_idempotent(freeda_home, tmp_path):
    path = _aimemory(tmp_path, [
        ("one fact", '["fact"]', "freeda", "2026-10-26T17:43:07+00:00"),
    ])
    assert mem.migrate_aimemory("owner", db_path=path)["migrated"] == 1
    again = mem.migrate_aimemory("owner", db_path=path)
    assert again["migrated"] == 0 and again["skipped"] == 1
    assert len(mem.search("owner", "one fact")) == 1


def test_migration_keeps_provenance(freeda_home, tmp_path):
    path = _aimemory(tmp_path, [
        ("the staging bridge runs on port 18790", '["fact"]', "freeda",
         "2026-10-26T17:43:07+00:00"),
    ])
    mem.migrate_aimemory("owner", db_path=path)
    item = mem.search("owner", "staging bridge")[0]
    assert any(s["note"].startswith("aimemory:") for s in item["sources"])


def test_migration_maps_unknown_tags_to_fact(freeda_home, tmp_path):
    path = _aimemory(tmp_path, [
        ("something odd", '["random"]', "freeda", "2026-10-26T17:43:07+00:00"),
    ])
    mem.migrate_aimemory("owner", db_path=path)
    assert mem.search("owner", "something odd")[0]["kind"] == "fact"


def test_migration_of_a_missing_database_is_a_noop(freeda_home, tmp_path):
    result = mem.migrate_aimemory("owner", db_path=tmp_path / "nope.db")
    assert result == {"migrated": 0, "skipped": 0, "available": False}
    assert mem.search("owner", "anything") == []
