"""Phase 4: archive ingestion, redaction at rest and FTS scope filtering."""
from __future__ import annotations

import json

from freeda_core import archive


def test_ingestion_is_idempotent(freeda_home):
    assert archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                               role="user", content="hello world")
    # A second ingest of the same key does not create a duplicate.
    assert not archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                                   role="user", content="hello world")
    assert archive.count_turns("owner") == 1


def test_reingest_updates_redaction_in_place(freeda_home):
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                        role="tool", source="tool:curl",
                        content="sk-abcdef0123456789ABCDEF")
    rows = archive.read_range("owner", "s", seq_from=0, seq_to=0)
    assert "[REDACTED:api_key]" in rows[0]["content"]
    assert rows[0]["redacted"] is True


def test_planted_fake_key_absent_from_rows_and_fts(freeda_home):
    fake = "sk-live0123456789ABCDEFghij"
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                        role="user", content=f"my key is {fake}")
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=1,
                        role="assistant", content="noted the pineapple plan")
    # Absent from the stored row.
    rows = archive.read_range("owner", "s")
    assert all(fake not in r["content"] for r in rows)
    assert rows[0]["content"].count("[REDACTED:api_key]") == 1
    # Absent from FTS results, while ordinary content is still found.
    assert archive.search("owner", fake) == []
    assert archive.search("owner", "pineapple plan")


def test_pyclaw_journal_skips_non_message_records_and_baks(freeda_home, tmp_path):
    path = tmp_path / "freeda-mlx.jsonl"
    rows = [
        {"type": "session", "id": "sid1", "version": 3},
        {"type": "message", "message": {"role": "user", "content": "first"}},
        {"type": "parent", "id": "x"},  # non-message: skipped
        {"type": "message", "message": {"role": "assistant", "content": "second"},
         "parentId": "x"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    assert archive.ingest_pyclaw("owner", "sid1", path) == 2
    assert archive.count_turns("owner", "sid1") == 2

    bak = tmp_path / "freeda-mlx.jsonl.1700000000.bak"
    bak.write_text(json.dumps(rows[1]) + "\n", encoding="utf-8")
    assert archive.ingest_pyclaw("owner", "sid1", bak) == 0


def test_ingest_all_reads_isolated_transcripts(freeda_home, isolated_transcripts):
    directory = isolated_transcripts["sessions"]
    rows = [
        {"type": "session", "id": "aaaa"},
        {"type": "message", "message": {"role": "user", "content": "archive me"}},
        {"type": "message", "message": {"role": "assistant", "content": "done"}},
    ]
    (directory / "freeda-openrouter.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    counts = archive.ingest_all("owner")
    assert counts["pyclaw"] == 2
    assert archive.count_turns("owner", "aaaa") == 2


def test_scan_reports_counts_and_never_values(freeda_home, tmp_path):
    path = tmp_path / "freeda-openrouter.jsonl"
    secret = "sk-abcdef0123456789ABCDEF"
    path.write_text(json.dumps({"type": "message", "message": {
        "role": "tool", "content": f"token {secret}"}}) + "\n", encoding="utf-8")
    report = archive.scan_transcripts([path])
    assert report["totals"].get("api_key") == 1
    assert report["files"]["freeda-openrouter.jsonl"]["api_key"] == 1
    # The report never carries the value.
    assert secret not in json.dumps(report)


def test_scope_is_applied_inside_the_fts_query(freeda_home, access_config):
    from freeda_core import access

    # A turn stored with owner scope...
    archive.ingest_turn("guest", session="g", segment="g.jsonl", seq=0,
                        role="user", content="owner scoped zebra fact",
                        scope="owner")
    assert archive.search("guest", "zebra")

    # ...is invisible once the guest role may only read its own scope.
    access_config("""
version = 1
[roles.guest]
modes = ["chat"]
allow = ["*"]
memory_scopes = ["all"]
[[principals]]
id = "guest"
name = "Guest"
role = "guest"
surfaces = ["desktop"]
""")
    guest = access.Principal(id="guest", name="Guest", kind="human",
                             role="guest", surface="desktop")
    with access.use(guest):
        assert archive.search("guest", "zebra") == []
