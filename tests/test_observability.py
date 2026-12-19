"""M7: observability — inspect explanations, why-matched recall and audit (L6, X6).

The M7 surface answers "why did you say that" from storage instead of guessing:

  * ``memory_inspect`` shows the item, where it came from (your words and when)
    and how many times it has been used (L6);
  * ``recall``/``mem.search`` carry a short ``why`` on each hit;
  * every remember/inspect/inbox/intent write leaves an audit record that names
    ids and counts only, never content;
  * the whole chain (X6) still holds across compactions: an approved decision
    and a pinned constraint answer a week later, a rejected item stays gone,
    and the episode pointer and matching skill are offered.
"""
from __future__ import annotations

import asyncio

from freeda_core import archive, audit, compaction, mem, recall, retrieve

from freeda_app.runtime import freeda_sessions


def _text(result) -> str:
    return result.content[0]["text"]


def _inspect(args: dict) -> str:
    from freeda_app.tools.memory_tier_tools import MemoryInspectTool

    return _text(asyncio.run(MemoryInspectTool().execute("c", args)))


def _recall(args: dict) -> str:
    from freeda_app.tools.memory_tier_tools import RecallTool

    return _text(asyncio.run(RecallTool().execute("c", args)))


def _audit(event: str) -> list[dict]:
    return [row for row in audit.read() if row.get("event") == event]


def _turns(n, start=0, prefix="turn"):
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": f"{prefix} {i}"} for i in range(start, start + n)]


# --------------------------------------------------------------------------- L6 inspect

def test_inspect_shows_item_source_and_use_count(freeda_home, isolated_transcripts):
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                        role="user", content="remember the staging port is 18800")
    turn_id = archive.search("owner", "staging port")[0]["id"]
    item = mem.remember("owner", kind="fact", text="the staging port is 18800",
                        explicit=True, turn_id=turn_id)

    out = _inspect({"id": item["id"]})
    assert item["id"] in out
    assert "the staging port is 18800" in out
    assert "used 0 time(s)" in out and "shown 0 time(s)" in out
    # The source points back at the owner's own turn, with their words.
    assert "s#s.jsonl#0-0" in out
    assert "you said:" in out and "staging port is 18800" in out

    mem.note_used("owner", [item["id"]])
    assert "used 1 time(s)" in _inspect({"id": item["id"]})


def test_inspect_can_find_the_best_match_by_query(freeda_home):
    mem.remember("owner", kind="fact", text="the staging port is 18800",
                 explicit=True)
    out = _inspect({"query": "staging port"})
    assert "18800" in out
    assert "no memory item" not in out


def test_inspect_reports_an_intent_trigger_once_or_repeating(freeda_home):
    once = mem.remember("owner", kind="intent", text="refresh the atlas",
                        trigger="keyword:atlas", explicit=True)
    again = mem.remember("owner", kind="intent", text="water the plants",
                         trigger="date:2020-01-01", repeat=True, explicit=True)
    assert "(fires once)" in _inspect({"id": once["id"]})
    assert "(repeats)" in _inspect({"id": again["id"]})


# --------------------------------------------------------------------------- why matched

def test_recall_lines_carry_a_why_reason(freeda_home):
    mem.remember("owner", kind="preference", text="prefer short replies",
                 explicit=True)
    out = _recall({"query": "short replies", "tiers": "long"})
    assert "prefer short replies" in out
    assert "[why:" in out


def test_search_results_carry_a_why_field(freeda_home):
    mem.remember("owner", kind="fact", text="the staging port is 18800",
                 explicit=True)
    hit = mem.search("owner", "staging port")[0]
    assert hit["why"]
    assert "fact" in hit["why"]


def test_episode_recall_explains_the_match(freeda_home, isolated_transcripts):
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=0,
                        role="user", content="we chose the jsonl segment format")
    found = recall.session_recall("owner", "segment format", session="s",
                                  depth="turns")
    assert found["results"]
    assert found["results"][0]["why"]


# --------------------------------------------------------------------------- audit

def test_remember_writes_an_audit_record_without_content(freeda_home):
    secret = "the vault code is quartz-harbor-77"
    item = mem.remember("owner", kind="fact", text=secret, explicit=True)
    rows = _audit("remember")
    assert rows and rows[-1]["id"] == item["id"]
    assert rows[-1]["kind"] == "fact" and rows[-1]["status"] == "active"
    # Content never lands in the log: ids and flags only.
    raw = audit.audit_path().read_text(encoding="utf-8")
    assert "quartz-harbor-77" not in raw and secret not in raw


def test_inspect_and_intent_firing_are_audited(freeda_home, isolated_transcripts):
    item = mem.remember("owner", kind="fact", text="the port is 18800",
                        explicit=True)
    mem.inspect("owner", item["id"])
    assert _audit("inspect")[-1]["id"] == item["id"]

    intent = mem.remember("owner", kind="intent", text="refresh the atlas",
                          trigger="keyword:atlas", explicit=True)
    retrieve.for_turn("open the atlas", "owner")
    fired = _audit("intent_fired")
    assert fired and fired[-1]["id"] == intent["id"]
    assert fired[-1]["kept"] is False       # one-shot, retired after firing


def test_inbox_accept_and_reject_are_audited(freeda_home):
    keep = mem.remember("owner", kind="fact", text="one", explicit=False)
    drop = mem.remember("owner", kind="fact", text="two", explicit=False)
    mem.accept("owner", keep["id"])
    mem.reject("owner", drop["id"])
    assert _audit("inbox_accept")[-1]["id"] == keep["id"]
    assert _audit("inbox_reject")[-1]["id"] == drop["id"]


# --------------------------------------------------------------------------- X6

def test_x6_down_the_whole_chain(freeda_home, isolated_transcripts):
    from freeda_app.tools import skill_tools

    session = "chat1"
    query = "remind me how we handled the segment format and what to avoid"

    # Day 1: a task with a decision and a pinned constraint, archived so the
    # episode keeps a pointer.
    archive.ingest_rows("owner", session, f"{session}.jsonl", [
        {"role": "user", "content": "we use the segment format jsonl"},
        {"role": "user", "content": "avoid committing the segment cache to git"},
    ])
    mem.remember("owner", kind="fact",
                 text="we use the segment format jsonl", explicit=True)
    mem.remember("owner", kind="preference",
                 text="avoid committing the segment cache to git", explicit=True)

    # Three inferred proposals: approve two, reject one.
    keep_a = mem.remember("owner", kind="fact",
                          text="the segment format keeps a stable pointer",
                          explicit=False)
    keep_b = mem.remember("owner", kind="fact",
                          text="the segment format is one file per range",
                          explicit=False)
    drop = mem.remember("owner", kind="fact",
                        text="the segment format should be xml someday",
                        explicit=False)
    mem.accept("owner", keep_a["id"])
    mem.accept("owner", keep_b["id"])
    mem.reject("owner", drop["id"])

    # Day 2 and 3: compact twice; the pinned constraint survives verbatim.
    pinned = {"decisions": ["use the segment format jsonl"],
              "constraints": ["avoid committing the segment cache to git"]}
    compaction.compact_now(session, turns=_turns(12), pinned=pinned,
                           old_segment=f"{session}.jsonl")
    compaction.compact_now(session, turns=_turns(12, start=100))
    stored = freeda_sessions.record(session)["pinned"]
    assert "avoid committing the segment cache to git" in stored["constraints"]

    # A skill created during the episode.
    skill_tools.add_skill("segment-format", "when handling the segment format",
                          "1. use jsonl\n2. keep pointers")
    skill_tools.promote("segment-format", evidence="test")

    # A week later, a new session.
    block = retrieve.for_turn(query, "owner", session="chat2",
                              max_items=20, budget_ratio_=0.5)
    assert block
    # The approved decision and the pinned constraint answer from long-term.
    assert "we use the segment format jsonl" in block
    assert "avoid committing the segment cache to git" in block
    assert "stable pointer" in block
    # The rejected proposal never reappears.
    assert "xml someday" not in block
    # The episode pointer is offered.
    assert f"({session}#" in block
    # The matching skill is offered.
    assert "[Skill match: segment-format" in block
