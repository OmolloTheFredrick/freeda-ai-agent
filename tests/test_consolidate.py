"""M5: consolidation and decay (tiers doc §6)."""
from __future__ import annotations

import time

from freeda_core import consolidate, mem, working


def _active(principal, query):
    return mem.search(principal, query, statuses=("active",))


# --------------------------------------------------------------------------- consolidate

def test_consolidate_creates_proposals_for_new_items(freeda_home):
    principal = "owner"
    session = "task1"
    working.add(principal, session, "Decisions", "Use 70% compaction threshold", pin=True)
    working.add(principal, session, "Constraints", "Do not edit existing transcripts", pin=True)
    working.add(principal, session, "Open items", "Decide segment file format", status="done")
    working.add(principal, session, "Findings", "PyClaw Session.save writes JSON")
    working.add(principal, session, "Refs", "freeda_core/compaction.py", kind="file")

    result = consolidate.consolidate(principal, session, summary="Task completed")
    assert len(result["proposals"]) == 5
    assert result["events"][0]["kind"] == "event"
    assert result["archived"] is not None
    # The working file should be archived and cleared.
    wf = working.load(principal, session)
    assert wf.is_empty()


def test_consolidate_skips_duplicate_and_bumps_salience(freeda_home):
    principal = "owner"
    session = "task1"
    # Pre-existing active item
    mem.remember(principal, kind="fact", text="Use 70% compaction threshold", explicit=True)
    item_id = _active(principal, "70%")[0]["id"]
    before = mem.get(principal, item_id)["salience"]

    working.add(principal, session, "Decisions", "Use 70% compaction threshold", pin=True)
    result = consolidate.consolidate(principal, session, summary="Task completed")
    # No new proposal for the duplicate.
    assert all("70%" not in p["text"] for p in result["proposals"])
    # Salience should have been bumped.
    after = mem.get(principal, item_id)["salience"]
    assert after > before


def test_consolidate_writes_one_event_with_segment_pointer(freeda_home):
    principal = "owner"
    session = "task1"
    working.add(principal, session, "Decisions", "Use JSONL for segments", pin=True)

    result = consolidate.consolidate(principal, session, summary="Segment decision made",
                                     segment="task1-20261122T100058.md")
    assert len(result["events"]) == 1
    event = result["events"][0]
    assert event["kind"] == "event"
    assert event["status"] == "active"
    # The segment pointer is in the source note.
    sources = mem.sources(principal, event["id"])
    assert any("segment:task1-20261122T100058.md" in s["note"] for s in sources)


def test_consolidate_of_empty_notebook_is_noop(freeda_home):
    result = consolidate.consolidate("owner", "empty-session")
    assert result["skipped"] is True
    assert result["proposals"] == []


def test_consolidate_respects_kill_switch(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_MEMORY", "off")
    working.add("owner", "task1", "Decisions", "Something", pin=True)
    result = consolidate.consolidate("owner", "task1")
    assert result["skipped"] is True


# --------------------------------------------------------------------------- decay

def test_decay_marks_stale_items(freeda_home):
    principal = "owner"
    # Create items with low salience, last used > 180 days ago.
    old_ts = int(1_700_000_000)  # ancient timestamp
    mem.remember(principal, kind="fact", text="old fact about widgets", explicit=True,
                 salience=0.2, ts=old_ts)
    # This one has decent salience but also old.
    mem.remember(principal, kind="fact", text="old but salient fact", explicit=True,
                 salience=0.5, ts=old_ts)
    # This one is recent, should not be staled.
    mem.remember(principal, kind="fact", text="recent fact", explicit=True,
                 salience=0.2, ts=int(time.time()))

    result = consolidate.decay(principal, now=old_ts + 200 * 86_400)
    assert result["stale"] >= 1  # "old fact about widgets" should be staled
    # "old but salient fact" has salience 0.5, above threshold 0.3, so not staled.
    # "recent fact" is recent, not staled.


def test_decay_expires_past_date_intents(freeda_home):
    principal = "owner"
    import time
    past = int(time.time()) - 10
    item1 = mem.remember(principal, kind="intent", text="do the thing now", explicit=True,
                 trigger=f"date:2020-01-01", ts=past)
    item2 = mem.remember(principal, kind="intent", text="future thing later", explicit=True,
                 trigger=f"date:2999-01-01", ts=past)
    result = consolidate.decay(principal)
    assert result["expired_intents"] == 1
    # The past intent should now be stale.
    past_intent = mem.get(principal, item1["id"])
    assert past_intent["status"] == "stale"
    # The future intent should remain active.
    future_intent = mem.get(principal, item2["id"])
    assert future_intent["status"] == "active"


def test_decay_detects_near_duplicates(freeda_home):
    principal = "owner"
    mem.remember(principal, kind="fact", text="the staging port is 18790", explicit=True)
    mem.remember(principal, kind="fact", text="staging port is 18790", explicit=True)
    # Two very similar active items.
    result = consolidate.decay(principal)
    assert result["merged"] >= 1


def test_dry_run_does_not_write(freeda_home):
    principal = "owner"
    old_ts = int(1_700_000_000)
    mem.remember(principal, kind="fact", text="dry run test", explicit=True,
                 salience=0.2, ts=old_ts)
    result = consolidate.decay(principal, now=old_ts + 200 * 86_400, dry_run=True)
    # No status change in dry run.
    item = mem.search(principal, "dry run test")[0]
    assert item["status"] == "active"