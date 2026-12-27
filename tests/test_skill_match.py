"""M6: skills are matched to the turn and offered before they are asked for."""
from __future__ import annotations

from freeda_core import retrieve, skill_match

from freeda_app.tools import skill_tools


def _active(skill_id: str, use_when: str, *, scope: str = "global") -> None:
    skill_tools.add_skill(skill_id, use_when,
                          "1. do the first thing\n2. do the second", scope=scope)
    skill_tools.promote(skill_id, evidence="test")


def test_match_finds_a_skill_by_its_use_when_line(freeda_home, isolated_transcripts):
    _active("migrate-contacts", "when migrating the contacts file to the new layout")
    hits = skill_match.match("please migrate the contacts file layout")
    assert [hit["id"] for hit in hits] == ["migrate-contacts"]
    assert hits[0]["scope"] == "global"


def test_unrelated_input_offers_nothing(freeda_home, isolated_transcripts):
    _active("migrate-contacts", "when migrating the contacts file")
    assert skill_match.match("what is the weather today?") == []
    assert skill_match.lines("what is the weather today?") == []


def test_a_draft_is_not_offered(freeda_home, isolated_transcripts):
    # A draft stays out of the index and out of matching until approved.
    skill_tools.add_skill("draft-only", "when migrating the contacts file",
                          "1. one\n2. two")
    assert skill_match.match("migrate the contacts file") == []


def test_at_most_two_lines_are_offered(freeda_home, isolated_transcripts):
    # P2: the turn gets a couple of pointers, never a catalog dump.
    _active("migrate-a", "when migrating the contacts file")
    _active("migrate-b", "when migrating the contacts file")
    _active("migrate-c", "when migrating the contacts file")
    hits = skill_match.match("migrate the contacts file layout")
    assert len(hits) == skill_match.MAX_SUGGESTIONS == 2


def test_retrieve_caps_skill_match_lines(freeda_home, isolated_transcripts):
    _active("migrate-a", "when migrating the contacts file")
    _active("migrate-b", "when migrating the contacts file")
    _active("migrate-c", "when migrating the contacts file")
    block = retrieve.for_turn("migrate the contacts file layout", "owner")
    assert block.count("[Skill match:") == 2


def test_a_project_skill_is_only_offered_in_its_project(freeda_home,
                                                        isolated_transcripts,
                                                        tmp_path, monkeypatch):
    # P4: a project skill must not leak into another project's turn.
    _active("deploy-this-project", "when deploying this project", scope="project")
    assert "deploy-this-project" in [h["id"] for h in
                                     skill_match.match("deploy this project")]
    other = tmp_path / "other-project"
    other.mkdir()
    monkeypatch.setattr(skill_tools, "project_root", lambda: other)
    assert "deploy-this-project" not in [h["id"] for h in
                                         skill_match.match("deploy this project")]


def test_suggest_reports_matches(freeda_home, isolated_transcripts):
    _active("migrate-contacts", "when migrating the contacts file")
    result = skill_match.suggest("migrate the contacts file", sequences={})
    assert result["matches"][0]["id"] == "migrate-contacts"
    assert result["candidates"] == []