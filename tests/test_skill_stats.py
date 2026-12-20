"""M6: skill outcomes accumulate, and repeated procedures become candidates."""
from __future__ import annotations

from freeda_core import archive, skill_match

from freeda_app.tools import skill_tools


def _active(skill_id: str, use_when: str = "when doing the thing") -> None:
    skill_tools.add_skill(skill_id, use_when, "1. one\n2. two")
    skill_tools.promote(skill_id, evidence="test")


# --------------------------------------------------------------------------- stats

def test_stats_count_outcomes(freeda_home, isolated_transcripts):
    _active("rotate-keys")
    assert skill_tools.record_use("rotate-keys", "success", "tests passed")[0]
    assert skill_tools.record_use("rotate-keys", "failed", "step 2 broke")[0]
    assert skill_tools.record_use("rotate-keys", "partial", "one of two done")[0]

    rows = skill_match.stats(skill_id="rotate-keys")
    assert len(rows) == 1
    row = rows[0]
    assert (row["uses"], row["successes"], row["failures"], row["partial"]) == (3, 1, 1, 1)
    assert row["last_outcome"] == "partial"
    assert row["last_used"] > 0


def test_stats_are_empty_before_any_use(freeda_home, isolated_transcripts):
    assert skill_match.stats() == []


# ----------------------------------------------------------------- revision proposal

def test_two_failures_propose_a_revision(freeda_home, isolated_transcripts):
    # P3: after the second failure she proposes, but never edits the recipe.
    _active("flaky")
    skill_tools.record_use("flaky", "failed", "step 1: permission denied")
    skill_tools.record_use("flaky", "failed", "step 1: permission denied")

    proposal = skill_match.failure_proposal("flaky")
    assert proposal is not None
    assert proposal["action"] == "revise"
    assert proposal["failures"] == 2
    assert "permission denied" in proposal["evidence"][-1]
    # The active recipe is unchanged: approval is what creates a new draft.
    found = skill_tools.find("flaky")
    assert found[2]["fields"]["status"] == skill_tools.STATUS_ACTIVE


def test_the_revision_proposal_shows_in_stats(freeda_home, isolated_transcripts):
    _active("flaky")
    skill_tools.record_use("flaky", "failed", "step 1: permission denied")
    skill_tools.record_use("flaky", "failed", "step 1: permission denied")
    assert [item["id"] for item in skill_match.proposals()] == ["flaky"]


def test_a_success_resets_the_failure_streak(freeda_home, isolated_transcripts):
    _active("recovering")
    skill_tools.record_use("recovering", "failed", "step 1 broke")
    skill_tools.record_use("recovering", "failed", "step 1 broke")
    skill_tools.record_use("recovering", "success", "it worked this time")
    assert skill_match.failure_proposal("recovering") is None


def test_one_failure_is_not_enough(freeda_home, isolated_transcripts):
    _active("newish")
    skill_tools.record_use("newish", "failed", "step 1 broke")
    assert skill_match.failure_proposal("newish") is None


# -------------------------------------------------------------- repeated procedures

def _session(session: str, names: list[str], segment: str = "s.jsonl"):
    return {session: [{"name": name, "segment": segment, "seq": i}
                      for i, name in enumerate(names)]}


def test_same_sequence_in_three_sessions_is_a_candidate(freeda_home,
                                                        isolated_transcripts):
    # P1: a procedure repeated across sessions becomes a draft candidate with
    # the evidence pointers, not an active skill.
    names = ["backup-files", "migrate-dry-run", "review-diff", "run-for-real"]
    sequences = {}
    for session in ("s1", "s2", "s3"):
        sequences.update(_session(session, names))

    found = skill_match.repeated_procedures(sequences=sequences)
    assert len(found) == 1
    candidate = found[0]
    assert candidate["steps"] == names
    assert candidate["repeats"] == 3
    assert all("#" in pointer for pointer in candidate["evidence"])
    assert candidate["suggested_id"]
    # It proposes a draft; nothing was written to the catalog.
    assert skill_tools.find(candidate["suggested_id"]) is None


def test_two_sessions_are_not_enough(freeda_home, isolated_transcripts):
    names = ["backup-files", "migrate-dry-run"]
    sequences = {}
    for session in ("s1", "s2"):
        sequences.update(_session(session, names))
    assert skill_match.repeated_procedures(sequences=sequences) == []


def test_one_tool_hammered_is_not_a_recipe(freeda_home, isolated_transcripts):
    sequences = {}
    for session in ("s1", "s2", "s3"):
        sequences.update(_session(session, ["exec"] * 4))
    assert skill_match.repeated_procedures(sequences=sequences) == []


def test_candidates_are_recovered_from_the_archive(freeda_home,
                                                   isolated_transcripts):
    names = ["backup-files", "migrate-dry-run", "run-for-real"]
    for session in ("s1", "s2", "s3"):
        for seq, name in enumerate(names):
            archive.ingest_turn("owner", session=session,
                                segment=f"{session}.jsonl", seq=seq,
                                role="tool", source=f"tool:{name}",
                                content="ok")
    found = skill_match.repeated_procedures("owner")
    assert found and found[0]["steps"] == names


def test_consolidation_queues_skill_candidates(freeda_home, isolated_transcripts):
    # P1: closing a task surfaces the candidate with its evidence; it is not
    # written as a skill.
    from freeda_core import consolidate, working

    names = ["backup-files", "migrate-dry-run", "run-for-real"]
    for session in ("s1", "s2", "s3"):
        for seq, name in enumerate(names):
            archive.ingest_turn("owner", session=session,
                                segment=f"{session}.jsonl", seq=seq,
                                role="tool", source=f"tool:{name}",
                                content="ok")
    working.add("owner", "task1", "Findings", "the migration worked")

    result = consolidate.consolidate("owner", "task1")
    candidates = result["skill_candidates"]
    assert candidates and candidates[0]["steps"] == names
    assert skill_tools.find(candidates[0]["suggested_id"]) is None