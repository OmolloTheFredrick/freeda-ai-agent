"""M1: the working block in the turn and in the hand-over (S2, S4, W2)."""
from __future__ import annotations

import asyncio

from freeda_app.runtime import freeda_sessions
from freeda_core import compaction, working


def _turns(n, start=0):
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": f"turn {i}"} for i in range(start, start + n)]


def _text(result) -> str:
    return result.content[0]["text"]


# --------------------------------------------------------------------------- turn block

def test_render_block_orders_and_marks(freeda_home):
    working.add("owner", "s1", "Goal", "ship M1")
    working.add("owner", "s1", "Decisions", "use injection only")     # pinned
    working.add("owner", "s1", "Constraints", "never edit transcripts")  # pinned
    working.add("owner", "s1", "Open items", "write the eval harness")
    working.add("owner", "s1", "Findings", "PyClaw writes JSON")

    block = working.render_block(working.load("owner", "s1"))
    assert block.startswith("[Working memory]")
    assert "Goal: ship M1" in block
    assert "Decisions (pinned):" in block and "use injection only" in block
    assert "Constraints (pinned):" in block and "never edit transcripts" in block
    assert "Open items:" in block and "write the eval harness" in block
    # Goal appears before the lower-priority sections.
    assert block.index("Goal:") < block.index("Findings:")


def test_render_block_drops_done_open_items(freeda_home):
    entry = working.add("owner", "s1", "Open items", "finished thing")
    working.add("owner", "s1", "Open items", "still open")
    working.update("owner", "s1", entry["id"], status="done")
    block = working.render_block(working.load("owner", "s1"))
    assert "still open" in block and "finished thing" not in block


def test_render_block_never_drops_pinned_when_capped(freeda_home):
    for i in range(8):
        working.add("owner", "s1", "Decisions", f"pinned decision {i} " + "d" * 30)
    for i in range(8):
        working.add("owner", "s1", "Findings", f"finding {i} " + "f" * 30)
    block = working.render_block(working.load("owner", "s1"), max_chars=400)
    assert all(f"pinned decision {i}" in block for i in range(8))
    # Findings are the first to be left out.
    assert "finding 0" not in block


def test_turn_block_injects_once_then_when_changed(freeda_home):
    working.reset_injection_state()
    working.add("owner", "s1", "Goal", "ship M1")
    first = working.turn_block("owner", "s1", segment="seg1.jsonl")
    assert "[Working memory]" in first
    # Unchanged in the same segment: nothing re-injected.
    assert working.turn_block("owner", "s1", segment="seg1.jsonl") == ""
    # Changed content: re-injected.
    working.add("owner", "s1", "Open items", "new open item")
    assert "new open item" in working.turn_block("owner", "s1", segment="seg1.jsonl")
    # New segment: re-injected even though the content is unchanged.
    assert "[Working memory]" in working.turn_block("owner", "s1", segment="seg2.jsonl")


def test_turn_block_empty_notebook_injects_nothing(freeda_home):
    working.reset_injection_state()
    assert working.turn_block("owner", "empty") == ""


# --------------------------------------------------------------------------- hand-over

def test_handover_contributions_only_pinned_and_open(freeda_home):
    working.add("owner", "s1", "Goal", "the migration")
    working.add("owner", "s1", "Decisions", "keep aliases")
    working.add("owner", "s1", "Findings", "a plain finding")
    entry = working.add("owner", "s1", "Open items", "done item")
    working.update("owner", "s1", entry["id"], status="done")
    working.add("owner", "s1", "Open items", "open item")
    contrib = working.handover_contributions("owner", "s1")
    assert contrib["goal"] == "the migration"
    assert contrib["decisions"] == ["keep aliases"]
    assert contrib["open_items"] == ["open item"]      # done item excluded
    assert "a plain finding" not in contrib["decisions"]


def test_w2_compaction_brings_working_goal_and_decisions_forward(
        freeda_home, isolated_transcripts):
    freeda_sessions.set_title("s1", "Chat")
    working.add("owner", "s1", "Goal", "complete the migration")
    working.add("owner", "s1", "Decisions", "use injection only")
    working.add("owner", "s1", "Open items", "write the eval harness")

    compaction.compact_now("s1", turns=_turns(20), old_segment="freeda-mlx.jsonl",
                           summariser=lambda _t: "Goal: continue")
    handover = compaction.handover_for_session("s1", consume=True)
    assert "complete the migration" in handover
    assert "use injection only" in handover
    assert "write the eval harness" in handover
    # And the session record keeps the pinned items for the next rotation.
    stored = freeda_sessions.record("s1")["pinned"]
    assert "use injection only" in stored["decisions"]


def test_s2_pinned_constraint_survives_three_compactions(
        freeda_home, isolated_transcripts):
    freeda_sessions.set_title("s1", "Chat")
    working.add("owner", "s1", "Constraints",
                "never edit the existing transcript files, only write new ones")
    for cycle in range(3):
        compaction.compact_now("s1", turns=_turns(20, start=cycle * 100),
                               old_segment=("freeda-mlx.jsonl" if cycle == 0 else ""),
                               summariser=lambda _t: "Goal: continue")
    # The constraint is still pinned in the notebook and carried forward.
    assert working.load("owner", "s1").in_section("Constraints")[0]["pinned"] is True
    text = working.get_text("owner", "s1", "Constraints")
    assert "never edit the existing transcript files" in text
    handover = compaction.handover_for_session("s1", consume=True)
    assert "never edit the existing transcript files" in handover


# --------------------------------------------------------------------------- context tools

def test_context_status_reports_real_numbers(freeda_home):
    from freeda_app.tools.working_tools import ContextStatusTool

    working.set_session("s1")
    freeda_sessions.set_context("s1", {"percent": 71.0, "used": 23265,
                                       "limit": 32768, "provider": "mlx",
                                       "model": "qwen/qwen3.5-9b"})
    freeda_sessions.patch("s1", active_segment="s1.seg2.jsonl",
                          segments=["s1.seg1.jsonl", "s1.seg2.jsonl"],
                          compactions=[{"from": "s1.seg1", "to": "s1.seg2"}],
                          tail_turns=8)
    out = _text(asyncio.run(ContextStatusTool().execute("c", {})))
    assert "71.0%" in out
    assert "23265" in out
    assert "70.0%" in out              # the threshold
    assert "s1.seg2.jsonl" in out


def test_context_status_estimates_turns_from_the_delta(freeda_home):
    from freeda_app.tools.working_tools import ContextStatusTool

    working.set_session("s1")
    freeda_sessions.set_context("s1", {"percent": 30.0, "used": 9000,
                                       "limit": 32768})
    freeda_sessions.patch("s1", last_percent=30.0, last_delta=10.0)
    out = _text(asyncio.run(ContextStatusTool().execute("c", {})))
    assert "roughly 4 turn(s) away" in out   # (70 - 30) / 10


def test_note_context_tracks_the_delta(freeda_home):
    compaction.note_context("s1", {"percent": 20.0, "used": 6000, "limit": 32768})
    compaction.note_context("s1", {"percent": 30.0, "used": 9000, "limit": 32768})
    assert freeda_sessions.record("s1")["last_delta"] == 10.0


def test_context_pin_creates_a_pinned_entry(freeda_home):
    from freeda_app.tools.working_tools import ContextPinTool

    working.set_session("s1")
    asyncio.run(ContextPinTool().execute(
        "c", {"text": "never touch prod", "section": "Constraints"}))
    entry = working.load("owner", "s1").in_section("Constraints")[0]
    assert entry["pinned"] is True and entry["text"] == "never touch prod"
