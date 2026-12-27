"""Phase 6 (§13.4): one store, supersession, the inbox and the forget cascade.

The long-term store is the ``facts`` table of the principal's ``archive.db`` --
there is no second ``memory.db``. Only active items reach retrieval; a proposal
waits in the inbox, a tainted fact is never auto-promoted, and forgetting a
source turn turns its dependent facts stale.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3

from freeda_core import access, archive, mem, paths
from test_access import SAMPLE

# The pre-§13.4 store schema, used to prove a legacy memory.db is folded in.
LEGACY_SCHEMA = """
CREATE TABLE mem (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'owner', project TEXT,
  status TEXT NOT NULL DEFAULT 'active', confidence REAL DEFAULT 0.8,
  salience REAL DEFAULT 0.5, created INTEGER, updated INTEGER,
  last_used INTEGER, use_count INTEGER DEFAULT 0, shown_count INTEGER DEFAULT 0,
  expires INTEGER, superseded_by TEXT, tainted INTEGER DEFAULT 0,
  trigger TEXT, repeat INTEGER DEFAULT 0
);
CREATE TABLE mem_sources (mem_id TEXT, turn_id INTEGER, note TEXT);
CREATE TABLE mem_events (ts INTEGER, mem_id TEXT, event TEXT, detail TEXT);
"""


def _p(pid: str, role: str) -> access.Principal:
    return access.Principal(id=pid, name=pid, kind="human", role=role,
                            surface="desktop")


def _text(result) -> str:
    return result.content[0]["text"]


def _resolve(mem_id, *, accept, text=None):
    from freeda_app.tools.memory_tier_tools import MemoryInboxResolveTool

    args = {"id": mem_id, "accept": accept}
    if text is not None:
        args["text"] = text
    return _text(asyncio.run(MemoryInboxResolveTool().execute("c", args)))


# --------------------------------------------------------------------------- one store

def test_the_store_lives_in_archive_db(freeda_home):
    assert mem.mem_path("owner") == archive.archive_path("owner")
    mem.remember("owner", kind="fact", text="there is one store only", explicit=True)
    root = paths.principal_root("owner")
    assert (root / "archive.db").exists()
    assert not (root / "memory.db").exists()
    with archive._connect("owner") as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"facts", "facts_fts", "fact_events", "sources"} <= tables


def test_a_pre_existing_memory_db_is_folded_in(freeda_home):
    legacy = paths.principal_root("owner") / "memory.db"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(legacy))
    conn.executescript(LEGACY_SCHEMA)
    conn.execute(
        "INSERT INTO mem(id, kind, text, scope, status, confidence, salience, "
        "created, updated) VALUES(?,?,?,?,?,?,?,?,?)",
        ("m_legacy01", "fact", "the old store held this fact", "owner",
         "active", 0.9, 0.5, 1000, 1000))
    conn.execute("INSERT INTO mem_sources(mem_id, turn_id, note) VALUES(?,?,?)",
                 ("m_legacy01", None, "extractor"))
    conn.execute("INSERT INTO mem_events(ts, mem_id, event, detail) VALUES(?,?,?,?)",
                 (1000, "m_legacy01", "created", "active"))
    conn.commit()
    conn.close()

    hits = mem.search("owner", "old store held")
    assert [h["id"] for h in hits] == ["m_legacy01"]
    assert hits[0]["sources"], "provenance came across with the row"
    with archive._connect("owner") as check:
        assert check.execute("SELECT COUNT(*) AS n FROM facts").fetchone()["n"] == 1


# --------------------------------------------------------------------------- visibility

def test_only_active_facts_reach_retrieval(freeda_home, isolated_transcripts):
    from freeda_core import retrieve

    mem.remember("owner", kind="fact", text="the staging host is beta",
                 explicit=True)
    block = retrieve.for_turn("what is the staging host", "owner")
    assert "beta" in block


def test_a_proposed_fact_never_reaches_a_prompt(freeda_home, isolated_transcripts):
    from freeda_core import retrieve

    item = mem.remember("owner", kind="fact", text="the vault passphrase is quartz",
                        explicit=False)
    assert item["status"] == "proposed"
    block = retrieve.for_turn("what is the vault passphrase", "owner")
    assert "quartz" not in block
    # It is waiting in the inbox, not in retrieval.
    assert [p["id"] for p in mem.proposed("owner")] == [item["id"]]


def test_a_guest_gets_zero_owner_facts(freeda_home, access_config):
    access_config(SAMPLE)
    mem.remember("owner", kind="fact", text="owner private codename falcon",
                 explicit=True, scope="owner")
    # A second principal is a different store entirely.
    assert mem.search("tg-1", "codename falcon") == []
    # Even pointed at the owner's store, a friend's read filter excludes it.
    with access.use(_p("tg-1", "friend")):
        assert [h["text"] for h in mem.search("owner", "codename falcon")] == []


# --------------------------------------------------------------------------- supersession

def test_supersession_keeps_only_the_active_version(freeda_home):
    old = mem.remember("owner", kind="fact", text="staging is port 18790",
                       explicit=True)
    new = mem.remember("owner", kind="fact", text="staging is port 18800",
                       explicit=True)
    assert mem.supersede("owner", old["id"], new["id"])
    hits = mem.search("owner", "staging port", statuses=("active",))
    assert [h["id"] for h in hits] == [new["id"]]
    # History stays reachable by id, with the link and the event trail.
    previous = mem.get("owner", old["id"])
    assert previous["status"] == "superseded"
    assert previous["superseded_by"] == new["id"]
    events = [e["event"] for e in mem.events("owner", old["id"])]
    assert "superseded" in events


# --------------------------------------------------------------------------- forgetting

def test_forgetting_a_source_turn_marks_dependent_facts_stale(freeda_home):
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                        role="user", content="the codename is zebra")
    turn_id = archive.read_range("owner", "s")[0]["id"]
    fact = mem.remember("owner", kind="fact", text="the codename is zebra",
                        explicit=True, turn_id=turn_id)
    assert mem.search("owner", "codename zebra", statuses=("active",))

    outcome = archive.forget("owner", query="zebra", confirm=True, aimemory=False)
    assert outcome["facts"] == [fact["id"]]
    # The fact is stale, so no retrieval path offers it any more.
    assert mem.get("owner", fact["id"])["status"] == "stale"
    assert mem.search("owner", "codename zebra", statuses=("active",)) == []
    assert mem.search("owner", "codename zebra") == []


# --------------------------------------------------------------------------- inbox promotion

def test_accepting_a_proposal_promotes_it_into_master_md(freeda_home):
    from freeda_core import memory_files

    item = mem.remember("owner", kind="preference", text="prefer short replies",
                        explicit=False)
    out = _resolve(item["id"], accept=True)
    assert "Promoted into master.md" in out
    master = memory_files.master_path("owner")
    body = master.read_text(encoding="utf-8")
    assert "prefer short replies" in body
    assert f"fact:{item['id']}" in body, "the entry carries a source pointer"


def test_a_tainted_fact_is_never_auto_promoted(freeda_home):
    from freeda_core import memory_files

    item = mem.remember("owner", kind="fact", text="the portal code is midnight",
                        explicit=False, tainted=True)
    out = _resolve(item["id"], accept=True)
    assert mem.get("owner", item["id"])["status"] == "active"
    assert "never auto-promoted" in out
    master = memory_files.master_path("owner")
    assert "midnight" not in (master.read_text(encoding="utf-8")
                              if master.exists() else "")
    # It is queued as a proposal instead of committed.
    pending = memory_files.list_pending(master)
    assert pending and "midnight" in pending[0]["body"]


# --------------------------------------------------------------------------- live provenance

def _journal(name: str, sid: str, user_text: str,
             answer: str = "noted") -> str:
    """Write a one-turn PyClaw v3 journal and return its path."""
    path = paths.home() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([
        json.dumps({"type": "session", "version": 3, "id": sid}),
        json.dumps({"type": "message", "id": "m1",
                    "message": {"role": "user", "content": user_text}}),
        json.dumps({"type": "message", "id": "m2",
                    "message": {"role": "assistant", "content": answer}}),
    ]) + "\n", encoding="utf-8")
    return str(path)


def test_live_extraction_records_a_real_turn_id(freeda_home):
    from freeda_core import extract

    text = "remember the launch code is zephyr-9"
    path = _journal("freeda-chat.jsonl", "s-live", text)
    result = extract.from_live_turn("owner", user_text=text, session="s-live",
                                    transcript_path=path)
    fact = result["active"][0]
    turn_id = archive.newest_turn_id("owner", "s-live", role="user")
    assert turn_id is not None
    sources = mem.get("owner", fact["id"])["sources"]
    assert [s["turn_id"] for s in sources] == [turn_id]
    # The note stays, but only as a secondary label.
    assert sources[0]["note"] == "extractor"


def test_every_active_live_fact_has_a_source_turn(freeda_home):
    from freeda_core import extract

    text = "remember the deploy window is Friday at 18:00"
    path = _journal("freeda-chat.jsonl", "s-live-2", text)
    extract.from_live_turn("owner", user_text=text, session="s-live-2",
                           transcript_path=path)
    # Regression guard (§13.4): every active fact points at a real turn.
    with archive._connect("owner") as conn:
        orphans = conn.execute(
            "SELECT f.id FROM facts f WHERE f.status='active' AND NOT EXISTS ("
            "SELECT 1 FROM sources s WHERE s.derived_kind='fact' "
            "AND s.derived_id=f.id AND s.turn_id IS NOT NULL)").fetchall()
    assert [r["id"] for r in orphans] == []


def test_forgetting_the_source_topic_reaches_a_live_fact(freeda_home):
    from freeda_core import extract

    text = "remember the codename is zebra"
    path = _journal("freeda-chat.jsonl", "s-live-3", text)
    result = extract.from_live_turn("owner", user_text=text, session="s-live-3",
                                    transcript_path=path)
    fact = result["active"][0]
    assert mem.search("owner", "codename zebra", statuses=("active",))

    outcome = archive.forget("owner", query="zebra", confirm=True, aimemory=False)
    assert outcome["facts"] == [fact["id"]]
    assert mem.get("owner", fact["id"])["status"] == "stale"
    assert mem.search("owner", "codename zebra", statuses=("active",)) == []

