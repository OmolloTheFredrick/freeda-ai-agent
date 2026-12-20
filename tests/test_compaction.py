"""Phase 5: compaction, hand-over and segment continuity (spec §12, §20.4–§20.6)."""
from __future__ import annotations

import time

from freeda_app.runtime import freeda_sessions
from freeda_core import archive, compaction, recall, segment, session_model


def _turns(n, start=0, prefix="turn"):
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": f"{prefix} {i}"} for i in range(start, start + n)]


# --------------------------------------------------------------------------- segment

def test_segment_roundtrip_redacts_on_the_way_in(freeda_home):
    path = segment.segment_path("owner", "s1", 1)
    segment.write_segment(path, session="s1", index=1, seq_base=0, turns=[
        {"role": "user", "content": "hello there"},
        {"role": "user", "content": "the key is sk-abcdef0123456789ABCDEF ok"},
    ])
    data = segment.read_segment(path)
    assert data["meta"]["session"] == "s1"
    assert data["meta"]["index"] == 1
    assert [t["seq"] for t in data["turns"]] == [0, 1]
    assert "sk-abcdef0123456789ABCDEF" not in data["turns"][1]["content"]
    assert "[REDACTED:" in data["turns"][1]["content"]


def test_segment_indices_and_next_index_are_ordered(freeda_home):
    for index in (1, 2, 5):
        segment.write_segment(segment.segment_path("owner", "s1", index),
                              session="s1", index=index, turns=[], seq_base=0)
    names = [p.name for p in segment.list_segments("owner", "s1")]
    assert names == ["s1.seg1.jsonl", "s1.seg2.jsonl", "s1.seg5.jsonl"]
    assert segment.next_index("owner", "s1") == 6


# --------------------------------------------------------------------------- trigger

def test_should_compact_on_threshold_and_turn_cap(monkeypatch):
    monkeypatch.setenv("FREEDA_COMPACT_THRESHOLD", "0.70")
    monkeypatch.setenv("FREEDA_COMPACT_TURN_CAP", "5")
    assert compaction.should_compact("mlx", "qwen/qwen3.5-9b", int(32768 * 0.71))
    assert not compaction.should_compact("mlx", "qwen/qwen3.5-9b", 100)
    assert compaction.should_compact("mlx", "qwen/qwen3.5-9b", 0, turn_count=5)


def test_should_compact_on_the_absolute_ceiling_regardless_of_window(monkeypatch):
    # A 1M-token window at 70% would wait until ~700k; the absolute ceiling
    # rotates far earlier, so live context stays bounded.
    monkeypatch.setenv("FREEDA_COMPACT_THRESHOLD", "0.70")
    monkeypatch.setenv("FREEDA_COMPACT_ABS_TOKENS", "120000")
    model = ("tokenharbor", "deepseek-v4.1-flash:free")
    assert not compaction.should_compact(*model, 100_000)   # 9.5% of 1M
    assert compaction.should_compact(*model, 120_000)       # ceiling hit
    # 0 disables the ceiling; the percentage threshold still applies.
    monkeypatch.setenv("FREEDA_COMPACT_ABS_TOKENS", "0")
    assert not compaction.should_compact(*model, 130_000)
    assert compaction.should_compact(*model, int(1_048_576 * 0.71))


def test_handover_cap_and_abs_tokens_are_env_tunable(monkeypatch):
    monkeypatch.setenv("FREEDA_COMPACT_ABS_TOKENS", "50000")
    assert compaction.abs_tokens() == 50_000
    monkeypatch.setenv("FREEDA_COMPACT_ABS_TOKENS", "nonsense")
    assert compaction.abs_tokens() == compaction.DEFAULT_ABS_TOKENS


def test_note_context_marks_due_at_the_absolute_ceiling(monkeypatch, freeda_home,
                                                         isolated_transcripts):
    monkeypatch.setenv("FREEDA_COMPACT_THRESHOLD", "0.70")
    monkeypatch.setenv("FREEDA_COMPACT_ABS_TOKENS", "120000")
    freeda_sessions.set_title("s1", "Chat")
    # 10% of a 1M window, but past the ceiling: due anyway.
    assert compaction.note_context("s1", {"percent": 10.0, "used": 130000,
                                          "limit": 1_048_576}) is True
    assert compaction.is_due("s1") is True


def test_note_context_marks_due_then_clears(monkeypatch, freeda_home, isolated_transcripts):
    monkeypatch.setenv("FREEDA_COMPACT_THRESHOLD", "0.70")
    freeda_sessions.set_title("s1", "Chat")
    assert compaction.note_context("s1", {"percent": 71.0, "used": 23000,
                                          "limit": 32768}) is True
    assert compaction.is_due("s1") is True
    compaction.note_context("s1", {"percent": 10.0})
    assert compaction.is_due("s1") is False


# --------------------------------------------------------------------------- cheapest step 1

def test_trim_clips_only_old_tool_outputs():
    turns = [{"role": "tool", "content": "x" * 1000, "tool_output": True}
             for _ in range(4)]
    turns += [{"role": "user", "content": "recent"} for _ in range(8)]
    out = compaction.trim_tool_outputs(turns, keep_recent=8, max_chars=100)
    assert out[0]["content"].endswith("[trimmed]")
    assert len(out[0]["content"]) <= 120
    assert out[4]["content"] == "recent"  # inside the recent window, untouched


# --------------------------------------------------------------------------- summaries

def test_parse_summary_reads_inline_and_block_forms():
    parsed = compaction.parse_summary(
        "Goal: ship phase 5\n"
        "Decisions:\n- use injection only\n- keep aimemory\n"
        "Constraints:\n- no secrets in prompts\n"
        "Open items:\n- write the eval harness\n"
        "Files touched: freeda_core/compaction.py, a/b.py")
    assert parsed["goal"] == "ship phase 5"
    assert parsed["decisions"] == ["use injection only", "keep aimemory"]
    assert parsed["constraints"] == ["no secrets in prompts"]
    assert parsed["open_items"] == ["write the eval harness"]
    assert "freeda_core/compaction.py" in parsed["files"]


def test_summariser_failure_falls_back_to_the_digest():
    def boom(_text):
        raise RuntimeError("model down")

    structured = compaction.summarise_turns(_turns(6), boom)
    assert structured["ok"] is False
    assert structured["digest"]  # the deterministic digest still has the text


# --------------------------------------------------------------------------- hand-over

def test_handover_keeps_pinned_verbatim_and_drops_the_tail():
    block = compaction.build_handover(
        segment_name="s.seg1.jsonl", goal="ship it",
        decisions=["keep me always"], constraints=["stay local"],
        open_items=["open item"], files=["file.py"],
        tail=[{"role": "user", "content": "tail-" + "x" * 60} for _ in range(6)],
        pointers=["s#s.seg1#0-3"], cap_chars=260)
    assert "keep me always" in block
    assert "stay local" in block
    assert len(block) <= 300
    # The long tail and file list are dropped before the pinned items.
    assert block.count("tail-") < 6


def test_handover_says_when_pinned_alone_exceeds_the_cap():
    decisions = ["decision-" + "d" * 60 for _ in range(12)]
    block = compaction.build_handover(
        segment_name="s.seg1.jsonl", decisions=decisions,
        constraints=["never drop me"], cap_chars=200)
    assert "Pinned items exceed the hand-over cap" in block
    assert all(d in block for d in decisions)
    assert "never drop me" in block


# --------------------------------------------------------------------------- compact_now

def test_compact_now_rotates_records_and_stashes_a_handover(freeda_home,
                                                            isolated_transcripts):
    freeda_sessions.set_title("s1", "Chat")
    result = compaction.compact_now(
        "s1", turns=_turns(20),
        summariser=lambda _t: ("Goal: ship phase 5\nDecisions:\n- keep A\n"
                               "Constraints:\n- constraint B\nOpen items:\n- tests"))
    assert result["summarised"] is True
    assert result["summarised_turns"] == 12
    assert result["turns"] == 8
    record = freeda_sessions.record("s1")
    assert record["active_segment"] == result["to_segment"] + ".jsonl"
    assert record["segments"] == [result["to_segment"] + ".jsonl"]
    assert record["compactions"] and record["compactions"][0]["to"] == result["to_segment"]
    assert record["pinned"]["decisions"] == ["keep A"]
    assert record["pinned"]["constraints"] == ["constraint B"]

    summaries = archive.summaries_for("owner", "s1")
    assert summaries and "keep A" in summaries[0]["body"]

    handover = compaction.handover_for_session("s1", consume=True)
    assert "[Handover from previous segment" in handover
    assert "keep A" in handover and "constraint B" in handover
    # Consumed: a second read returns nothing.
    assert compaction.handover_for_session("s1", consume=True) == ""


def test_sequence_numbers_continue_across_rotations(freeda_home, isolated_transcripts):
    compaction.compact_now("s1", turns=_turns(12), old_segment="freeda-mlx.jsonl")
    compaction.compact_now("s1", turns=_turns(12, start=100))
    paths = segment.list_segments("owner", "s1")
    first_seqs = [t["seq"] for t in segment.read_turns(paths[0])]
    second_seqs = [t["seq"] for t in segment.read_turns(paths[1])]
    assert second_seqs and min(second_seqs) > max(first_seqs)
    every = [t["seq"] for t in segment.all_turns("owner", "s1")]
    assert len(every) == len(set(every))  # no sequence number reused


def test_swap_survives_a_crash_between_write_and_index(freeda_home,
                                                       isolated_transcripts,
                                                       monkeypatch):
    compaction.compact_now("s1", turns=_turns(12), old_segment="freeda-mlx.jsonl")
    active = freeda_sessions.record("s1")["active_segment"]
    before = segment.read_segment(segment.segment_path("owner", "s1", 1))

    def boom(_data):
        raise OSError("crash before the pointer swap")

    monkeypatch.setattr(freeda_sessions, "_save_index", boom)
    compaction.compact_now("s1", turns=_turns(12, start=50))

    # The swap never happened: the old active segment and its bytes are intact.
    assert freeda_sessions.record("s1")["active_segment"] == active
    assert segment.read_segment(segment.segment_path("owner", "s1", 1)) == before
    # The new file was written first, so it exists as a harmless orphan.
    assert segment.segment_path("owner", "s1", 2).exists()


def test_summariser_failure_does_not_delay_or_lose_the_segment(freeda_home,
                                                               isolated_transcripts):
    def boom(_text):
        raise RuntimeError("model down")

    started = time.monotonic()
    result = compaction.compact_now("s1", turns=_turns(20), summariser=boom)
    elapsed = time.monotonic() - started
    assert elapsed < 2.0                       # never blocks the turn
    assert result["ok"] is False
    assert result["to_segment"]              # the segment was still written
    # A failed model summary still stores the deterministic digest, so recall
    # does not regress; the model summary is retried in the background.
    assert result["summary_id"] != 0
    assert segment.read_turns(segment.segment_path(
        "owner", "s1", segment.index_of(result["to_segment"] + ".jsonl")))
    body = archive.summaries_for("owner", "s1")[0]["body"]
    assert "turn 0" in body                    # the digest kept the raw text


def test_background_summary_returns_immediately_and_still_rotates(freeda_home,
                                                                 isolated_transcripts):
    calls = {"n": 0}

    def slow(_text):
        calls["n"] += 1
        time.sleep(0.5)
        return "Goal: bg\nDecisions:\n- from background"

    started = time.monotonic()
    result = compaction.compact_now("s1", turns=_turns(20), summariser=slow,
                                    background_summary=True)
    assert time.monotonic() - started < 0.4    # the summariser ran off-path
    assert result["summarised"] is True
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if freeda_sessions.record("s1").get("pinned", {}).get("decisions") == ["from background"]:
            break
        time.sleep(0.05)
    assert freeda_sessions.record("s1")["pinned"]["decisions"] == ["from background"]


def test_stale_summaries_are_ignored_until_regenerated(freeda_home,
                                                       isolated_transcripts):
    summary_id = archive.add_summary("owner", session="s1", segment="s1.seg1.jsonl",
                                     turn_from=0, turn_to=5,
                                     body="the vault passphrase is quartz-harbor-77")
    assert recall.session_recall("owner", "quartz-harbor-77", session="s1")["results"]
    archive.mark_stale("owner", [summary_id])
    fresh = archive.summaries_for("owner", "s1")
    assert fresh == []  # stale rows are filtered out of recall
