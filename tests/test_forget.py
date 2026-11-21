"""Phase 4: cascade forgetting (spec §11.4)."""
from __future__ import annotations

import sqlite3

from freeda_core import archive, audit


def _seed() -> tuple[int, int]:
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                        role="user", content="remember the secret codename zebra")
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=1,
                        role="assistant", content="noted")
    rows = archive.read_range("owner", "s")
    ids = {r["seq"]: r["id"] for r in rows}
    return ids[0], ids[1]


def test_forget_requires_confirmation(freeda_home):
    _seed()
    outcome = archive.forget("owner", query="zebra")
    assert outcome["confirmed"] is False
    assert outcome["preview"]["turns"] == 1
    # Nothing changed.
    assert archive.search("owner", "zebra")


def test_forget_blanks_turn_and_removes_it_from_fts(freeda_home):
    turn_id, _ = _seed()
    outcome = archive.forget("owner", query="zebra", confirm=True)
    assert outcome["turns"] == [turn_id]
    assert archive.search("owner", "zebra") == []
    # The row survives (sequence numbers stay valid) but is blanked.
    with archive._connect("owner") as conn:
        row = conn.execute("SELECT content, deleted_at FROM turns WHERE id=?",
                           (turn_id,)).fetchone()
    assert row["content"] == ""
    assert row["deleted_at"]


def test_forget_marks_dependent_summaries_stale(freeda_home):
    turn_id, _ = _seed()
    summary_id = archive.add_summary("owner", session="s", segment="s.jsonl",
                                     turn_from=0, turn_to=0,
                                     body="codename zebra was agreed",
                                     turn_ids=[turn_id])
    assert archive.summaries_for("owner", "s")[0]["stale"] == 0
    archive.forget("owner", query="zebra", confirm=True)
    stale = archive.summaries_for("owner", "s", include_stale=True)
    assert stale[0]["id"] == summary_id
    assert stale[0]["stale"] == 1
    # Anchor: retrieval ignores stale summaries.
    assert archive.summaries_for("owner", "s") == []


def test_forget_writes_an_audit_record_by_id_and_count(freeda_home):
    turn_id, _ = _seed()
    archive.forget("owner", query="zebra", confirm=True)
    records = [r for r in audit.read() if r.get("event") == "forget"]
    assert len(records) == 1
    record = records[0]
    assert record["turns"] == 1
    assert record["turn_ids"] == [turn_id]
    # Never by content.
    assert "zebra" not in str(record)


def test_forget_aimemory_deletes_matching_rows(freeda_home, tmp_path):
    db = tmp_path / "aimemory.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, tags TEXT)")
    conn.execute("INSERT INTO memories(content, tags) VALUES (?, ?)",
                 ("the zebra codename", "[]"))
    conn.execute("INSERT INTO memories(content, tags) VALUES (?, ?)",
                 ("unrelated banana", "[]"))
    conn.commit()
    conn.close()

    deleted = archive.forget_aimemory("zebra", db_path=db)
    assert deleted == 1
    conn = sqlite3.connect(str(db))
    left = [r[0] for r in conn.execute("SELECT content FROM memories")]
    conn.close()
    assert left == ["unrelated banana"]
