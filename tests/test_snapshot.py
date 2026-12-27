"""Phase 7 (§14): the on-demand snapshot and project chronicle.

Covers the acceptance criteria: scope-filtered content, a cache hit that makes
no model call, exact invalidation on forget / supersession / rejection, a
snapshot built before a forget no longer containing the forgotten fact, and the
hand-over budget cap.
"""
from __future__ import annotations

import asyncio
import json
import threading

from freeda_core import access, archive, compaction, mem, snapshot
from test_access import SAMPLE


def _p(pid: str, role: str) -> access.Principal:
    return access.Principal(id=pid, name=pid, kind="human", role=role,
                            surface="desktop")


def _text(result) -> str:
    return result.content[0]["text"]


def _owner_turn(session: str, seq: int, text: str, *, scope: str = "owner") -> int:
    archive.ingest_turn("owner", session=session, segment=f"{session}.jsonl",
                        seq=seq, role="user", content=text, scope=scope)
    return archive.read_range("owner", session)[-1]["id"]


# --------------------------------------------------------------------------- scope

def test_snapshot_is_scope_filtered_for_a_non_owner(freeda_home, access_config):
    access_config(SAMPLE)
    private = mem.remember("owner", kind="fact", text="owner private codename falcon",
                           explicit=True, scope="owner")
    shared = mem.remember("owner", kind="fact", text="the shared team motto is rise",
                          explicit=True, scope="all")

    owner = snapshot.memory_snapshot("owner", refresh=True)
    assert "falcon" in owner["text"] and "rise" in owner["text"]

    with access.use(_p("tg-1", "friend")):
        friend = snapshot.memory_snapshot("owner", refresh=True)
    assert "falcon" not in friend["text"], "owner-scoped content leaked"
    assert "rise" in friend["text"], "a shared fact is still visible"
    assert private["id"] not in friend["fact_ids"]
    assert shared["id"] in friend["fact_ids"]


def test_owner_only_summaries_are_hidden_from_a_non_owner(freeda_home, access_config):
    access_config(SAMPLE)
    private_id = _owner_turn("private", 0, "a private owner detail")
    archive.add_summary("owner", session="private", segment="private.jsonl",
                        turn_from=0, turn_to=0, body="owner-only summary lavender",
                        turn_ids=[private_id])
    shared_id = _owner_turn("shared", 0, "a shared team detail", scope="all")
    archive.add_summary("owner", session="shared", segment="shared.jsonl",
                        turn_from=0, turn_to=0, body="shared summary marigold",
                        turn_ids=[shared_id])

    owner = snapshot.memory_snapshot("owner", refresh=True)
    assert "lavender" in owner["text"] and "marigold" in owner["text"]

    with access.use(_p("tg-1", "friend")):
        friend = snapshot.memory_snapshot("owner", refresh=True)
    assert "lavender" not in friend["text"], "owner-only summary leaked"
    assert "marigold" in friend["text"], "a shared summary is still visible"


def test_proposed_and_superseded_facts_never_appear(freeda_home):
    mem.remember("owner", kind="fact", text="the vault passphrase is quartz",
                 explicit=False)  # proposed
    old = mem.remember("owner", kind="fact", text="staging is port 18790",
                       explicit=True)
    new = mem.remember("owner", kind="fact", text="staging is port 18800",
                       explicit=True)
    mem.supersede("owner", old["id"], new["id"])

    snap = snapshot.memory_snapshot("owner", refresh=True)
    assert "quartz" not in snap["text"], "a proposal must never appear"
    assert "18790" not in snap["text"], "a superseded fact must never appear"
    assert "18800" in snap["text"]


# --------------------------------------------------------------------------- cache

def test_a_cache_hit_makes_no_model_call(freeda_home):
    mem.remember("owner", kind="fact", text="the codename is falcon", explicit=True)
    calls: list[str] = []

    def summariser(raw: str) -> str:
        calls.append(raw)
        return "OWNER OVERVIEW"

    first = snapshot.memory_snapshot("owner", summariser=summariser, now=1000)
    assert first["mode"] == "build" and first["text"] == "OWNER OVERVIEW"
    assert len(calls) == 1

    second = snapshot.memory_snapshot("owner", summariser=summariser, now=1010)
    assert second["mode"] == "cache" and second["cached"] is True
    assert second["text"] == "OWNER OVERVIEW"
    assert len(calls) == 1, "a cache hit must not call the summariser"


def test_a_ttl_expiry_serves_the_cache_and_marks_it_stale(freeda_home):
    mem.remember("owner", kind="fact", text="the codename is falcon", explicit=True)
    snapshot.memory_snapshot("owner", now=1000)
    later = snapshot.memory_snapshot("owner", now=1000 + 7200)
    assert later["mode"] == "stale" and later["stale"] is True
    assert "falcon" in later["text"]
    # An explicit refresh rebuilds and re-freshens.
    refreshed = snapshot.memory_snapshot("owner", refresh=True, now=1000 + 7200)
    assert refreshed["mode"] == "refresh" and snapshot.is_fresh(
        "owner", now=1000 + 7200)


# --------------------------------------------------------------------------- invalidation

def test_a_forget_invalidates_and_removes_the_fact(freeda_home):
    turn_id = _owner_turn("s", 0, "the codename is zebra")
    fact = mem.remember("owner", kind="fact", text="the codename is zebra",
                        explicit=True, turn_id=turn_id)
    built = snapshot.memory_snapshot("owner", refresh=True)
    assert "zebra" in built["text"] and fact["id"] in built["fact_ids"]
    assert snapshot.is_fresh("owner")

    outcome = archive.forget("owner", query="zebra", confirm=True, aimemory=False)
    assert outcome["facts"] == [fact["id"]]
    # The hook evicted the entry; nothing needs to be re-read to know it is bad.
    assert snapshot._load_cache("owner") == {}
    assert snapshot.is_fresh("owner") is False

    after = snapshot.memory_snapshot("owner")
    assert "zebra" not in after["text"], "a forgotten fact resurfaced"


def test_a_supersession_invalidates_the_snapshot(freeda_home):
    old = mem.remember("owner", kind="fact", text="staging is port 18790",
                       explicit=True)
    snapshot.memory_snapshot("owner", refresh=True)
    assert snapshot.is_fresh("owner")

    new = mem.remember("owner", kind="fact", text="staging is port 18800",
                       explicit=True)
    mem.supersede("owner", old["id"], new["id"])
    assert snapshot._load_cache("owner") == {}, "supersede must evict the cache"
    assert snapshot.is_fresh("owner") is False

    after = snapshot.memory_snapshot("owner")
    assert "18790" not in after["text"] and "18800" in after["text"]


def test_a_rejection_invalidates_the_snapshot(freeda_home):
    fact = mem.remember("owner", kind="fact", text="the vault code is quartz",
                        explicit=True)
    snapshot.memory_snapshot("owner", refresh=True)
    assert snapshot.is_fresh("owner")

    mem.reject("owner", fact["id"])
    assert snapshot._load_cache("owner") == {}, "rejection must evict the cache"
    assert snapshot.is_fresh("owner") is False
    assert "quartz" not in snapshot.memory_snapshot("owner")["text"]


def test_an_unrelated_rejection_leaves_the_snapshot_fresh(freeda_home):
    mem.remember("owner", kind="fact", text="the codename is falcon", explicit=True)
    snapshot.memory_snapshot("owner", refresh=True)

    unrelated = mem.remember("owner", kind="fact", text="an unrelated idea",
                             explicit=False)  # proposed, never in the snapshot
    mem.reject("owner", unrelated["id"])
    # Exact invalidation: a proposal that never entered the snapshot does not
    # needlessly evict a good cache entry.
    assert snapshot._load_cache("owner")
    assert snapshot.is_fresh("owner") is True


# --------------------------------------------------------------------------- hardening

def test_a_cache_hit_rechecks_the_liveness_of_recorded_ids(freeda_home):
    fact = mem.remember("owner", kind="fact", text="the codename is falcon",
                        explicit=True)
    snapshot.memory_snapshot("owner", refresh=True)
    assert snapshot.is_fresh("owner")

    # Flip the status *without* going through the invalidation hook, the way a
    # direct DB edit or a missed hook would. The hit must still not serve it.
    mem.update("owner", fact["id"], status="stale")
    assert snapshot.is_fresh("owner") is False

    hit = snapshot.memory_snapshot("owner")
    assert hit["mode"] == "pointers", "a dead id must not be served from cache"
    assert "falcon" not in hit["text"]

    rebuilt = snapshot.memory_snapshot("owner", refresh=True)
    assert "falcon" not in rebuilt["text"]


def test_a_forget_wipes_the_whole_snapshot_cache(freeda_home):
    mem.remember("owner", kind="fact", text="a global fact stays put",
                 explicit=True)
    mem.remember("owner", kind="fact", text="the alpha project uses rust",
                 explicit=True, project="alpha")
    snapshot.memory_snapshot("owner", refresh=True)
    snapshot.memory_chronicle("owner", project="alpha", refresh=True)
    assert set(snapshot._load_cache("owner")) == {"all|", "project|alpha"}

    # Forgetting one project fact wipes *every* entry for the principal, not
    # only the chronicle that named it.
    mem.forget("owner", query="rust", confirm=True)
    assert snapshot._load_cache("owner") == {}


def test_two_writers_do_not_lose_an_entry(freeda_home):
    mem.remember("owner", kind="fact", text="the codename is falcon", explicit=True)
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def worker(scope: str, project: str) -> None:
        try:
            barrier.wait(timeout=5)
            for _ in range(25):
                snapshot._store("owner", scope=scope, project=project,
                                result={"text": f"{scope}:{project}",
                                        "fact_ids": [], "summary_ids": [],
                                        "token_count": 1})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=("all", "")),
               threading.Thread(target=worker, args=("project", "alpha"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert errors == []
    payload = json.loads(snapshot._cache_path("owner").read_text(encoding="utf-8"))
    assert set(payload["entries"]) >= {"all|", "project|alpha"}


def test_snapshot_writes_are_atomic(freeda_home, monkeypatch):
    snapshot._store("owner", scope="all", project="",
                    result={"text": "first", "fact_ids": [], "summary_ids": [],
                            "token_count": 1})
    before = snapshot._cache_path("owner").read_text(encoding="utf-8")

    def boom(*args, **kwargs):
        raise RuntimeError("simulated crash before the rename")

    monkeypatch.setattr("os.replace", boom)
    try:
        snapshot._store("owner", scope="all", project="",
                        result={"text": "second", "fact_ids": [],
                                "summary_ids": [], "token_count": 1})
    except RuntimeError:
        pass

    # The old file is untouched and no temp file was left behind: the write goes
    # to a temp file and only lands on success.
    assert snapshot._cache_path("owner").read_text(encoding="utf-8") == before
    leftovers = [p.name for p in snapshot._cache_path("owner").parent.iterdir()
                 if p.name.startswith(".snapshots.json.")]
    assert leftovers == []


# --------------------------------------------------------------------------- budget + tools

def test_the_snapshot_is_capped_to_the_handover_budget(freeda_home):
    mem.remember("owner", kind="fact", text="the codename is falcon", explicit=True)
    big = snapshot.memory_snapshot("owner", refresh=True,
                                   summariser=lambda raw: "x" * 100_000)
    cap = compaction.handover_cap("", "")
    assert len(big["text"]) <= cap
    assert 0 < big["token_count"] <= cap // 4 + 1


def test_the_chronicle_is_project_scoped(freeda_home):
    mem.remember("owner", kind="fact", text="project alpha uses rust",
                 explicit=True, project="alpha")
    mem.remember("owner", kind="fact", text="project beta uses go",
                 explicit=True, project="beta")
    alpha = snapshot.memory_chronicle("owner", project="alpha", refresh=True)
    assert "rust" in alpha["text"]
    assert "go" not in alpha["text"]


def test_the_tools_render_a_snapshot_and_chronicle(freeda_home):
    from freeda_app.tools.memory_tier_tools import MemoryChronicleTool, MemorySnapshotTool

    mem.remember("owner", kind="fact", text="the codename is falcon",
                 explicit=True, project="alpha")

    snap = asyncio.run(MemorySnapshotTool().execute("c", {}))
    assert "Memory snapshot" in _text(snap)
    assert "falcon" in _text(snap)

    long_form = asyncio.run(MemorySnapshotTool().execute(
        "c", {"scope": "project", "project": "alpha"}))
    assert "falcon" in _text(long_form)

    chronicle = asyncio.run(MemoryChronicleTool().execute(
        "c", {"project": "alpha"}))
    assert "Project chronicle (alpha)" in _text(chronicle)
    assert "falcon" in _text(chronicle)

    missing = asyncio.run(MemoryChronicleTool().execute("c", {}))
    assert missing.is_error
