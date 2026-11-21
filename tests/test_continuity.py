"""Phase 4 / §20: automatic retrieval, scoped recall and drill-down (first half)."""
from __future__ import annotations

from freeda_core import archive, recall


def _ingest_fact(session="chat1", segment="chat1.jsonl", seq=0,
                 text="the vault passphrase is quartz-harbor-77"):
    archive.ingest_turn("owner", session=session, segment=segment, seq=seq,
                        role="user", content=text)


def test_trivial_input_gets_no_injection(freeda_home, isolated_transcripts):
    _ingest_fact()
    assert recall.is_trivial("hi") is True
    assert recall.is_trivial("ok") is True
    assert recall.retrieve_for_turn("hi", "owner", session="chat1") == ""


def test_retrieval_injects_a_snippet_with_a_pointer(freeda_home, isolated_transcripts):
    _ingest_fact()
    block = recall.retrieve_for_turn("what is the vault passphrase?", "owner",
                                     session="chat1")
    assert block.startswith("[Relevant memory]")
    assert "quartz-harbor-77" in block
    assert "(chat1#" in block  # session#segment#range pointer


def test_retrieval_returns_nothing_on_an_empty_archive(freeda_home, isolated_transcripts):
    assert recall.retrieve_for_turn("what about the quartz plan?", "owner") == ""


def test_second_principal_never_sees_the_fact(freeda_home, isolated_transcripts):
    _ingest_fact()
    assert recall.retrieve_for_turn("what is the vault passphrase?", "guest") == ""
    assert recall.session_search("guest", "quartz-harbor-77") == []
    assert recall.session_search("owner", "quartz-harbor-77")


def test_recall_in_200_turn_archive_returns_the_right_pointer(freeda_home,
                                                              isolated_transcripts):
    rows = [{"role": "user", "content": f"filler turn number {i}"} for i in range(200)]
    rows[137] = {"role": "user", "content": "the unique token quokka137 lives here"}
    archive.ingest_rows("owner", "big", "big.jsonl", rows)

    outcome = recall.session_recall("owner", "quokka137", session="big")
    hits = outcome["results"]
    assert hits
    assert hits[0]["segment"] == "big.jsonl"
    assert hits[0]["seq_from"] == 137
    assert hits[0]["pointer"] == "big#big#137-137"


def test_depth_turns_drills_into_the_raw_turn(freeda_home, isolated_transcripts):
    rows = [{"role": "user", "content": f"filler {i}"} for i in range(120)]
    rows[42] = {"role": "user", "content": "the marmalade recipe is in the blue folder"}
    archive.ingest_rows("owner", "big", "big.jsonl", rows)

    outcome = recall.session_recall("owner", "marmalade recipe", session="big",
                                    depth="turns")
    hit = outcome["results"][0]
    raw = recall.session_read("owner", hit["session"],
                              seq_from=hit["seq_from"], seq_to=hit["seq_to"])
    assert raw and "marmalade recipe" in raw[0]["content"]
    assert raw[0]["seq"] == 42


def test_scope_auto_widens_only_when_the_session_misses(freeda_home, monkeypatch,
                                                        isolated_transcripts):
    monkeypatch.setattr(recall, "AUTO_SCORE_FLOOR", 0.0)
    archive.ingest_turn("owner", session="A", segment="A.jsonl", seq=0,
                        role="user", content="the rotating trombone collection")

    strong = recall.session_recall("owner", "rotating trombone collection", session="A")
    assert strong["widened"] is False

    weak = recall.session_recall("owner", "rotating trombone collection", session="Z")
    assert weak["results"]  # found after widening
    assert weak["widened"] is True


def test_depth_summary_returns_summaries_with_pointers(freeda_home,
                                                       isolated_transcripts):
    archive.ingest_turn("owner", session="s", segment="s.jsonl", seq=5,
                        role="user", content="we signed the otters contract")
    archive.add_summary("owner", session="s", segment="s.jsonl",
                        turn_from=5, turn_to=5,
                        body="the otters contract was signed")
    outcome = recall.session_recall("owner", "otters contract", session="s")
    assert outcome["results"][0]["level"] == "summary"
    assert outcome["results"][0]["pointer"] == "s#s.jsonl#5-5"
    assert outcome["results"][0]["stale"] is False


def test_retrieval_stays_within_its_latency_budget(freeda_home, isolated_transcripts):
    import time

    archive.ingest_rows("owner", "s", "s.jsonl",
                        [{"role": "user", "content": f"entry {i} about orchids"}
                         for i in range(200)])
    started = time.monotonic()
    block = recall.retrieve_for_turn("tell me about the orchids plan", "owner",
                                     session="s")
    elapsed_ms = (time.monotonic() - started) * 1000.0
    assert block
    assert elapsed_ms < 500  # well inside a turn; the soft budget is 200 ms
