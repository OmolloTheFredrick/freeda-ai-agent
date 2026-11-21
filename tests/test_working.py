"""M0: per-session working memory (tiers doc §3.2, scenario W1/W3)."""
from __future__ import annotations

from freeda_core import working


def _plan(wf):
    return {s: [e["text"] for e in wf.in_section(s)] for s in working.SECTIONS}


# --------------------------------------------------------------------------- format

def test_add_writes_the_fixed_sections_and_pins_decisions(freeda_home):
    working.add("owner", "s1", "Goal", "Migrate the identity file")
    working.add("owner", "s1", "Decisions", "Keep aimemory as an alias")
    working.add("owner", "s1", "Findings", "PyClaw writes JSON")

    wf = working.load("owner", "s1")
    assert _plan(wf)["Goal"] == ["Migrate the identity file"]
    assert _plan(wf)["Decisions"] == ["Keep aimemory as an alias"]
    assert _plan(wf)["Findings"] == ["PyClaw writes JSON"]

    # Decisions pin by default; Findings does not.
    assert wf.in_section("Decisions")[0]["pinned"] is True
    assert wf.in_section("Findings")[0]["pinned"] is False

    # The rendered file carries the entry comment and every heading.
    text = working.path("owner", "s1").read_text()
    assert "# Working memory:" in text
    assert "<!-- session: s1" in text
    for section in working.SECTIONS:
        assert f"## {section}" in text
    assert "<!-- pinned: yes" in text


def test_parse_round_trips_render(freeda_home):
    working.add("owner", "s1", "Constraints", "Do not rewrite transcripts")
    wf = working.load("owner", "s1")
    again = working.parse(wf.render())
    assert _plan(again) == _plan(wf)
    assert again.in_section("Constraints")[0]["pinned"] is True


def test_sections_accept_aliases_and_default_to_findings(freeda_home):
    entry = working.add("owner", "s1", "notes", "an aside")
    assert entry["section"] == "Findings"
    entry = working.add("owner", "s1", "todo", "finish tests")
    assert entry["section"] == "Open items"


# --------------------------------------------------------------------------- W1 / W3

def test_w1_status_lists_open_items_first(freeda_home):
    working.add("owner", "A", "Goal", "Migrate the identity file")
    working.add("owner", "A", "Decisions", "keep aliases for one release")
    working.add("owner", "A", "Open items", "decide the file format")
    status = working.load("owner", "A").status()
    assert status.splitlines()[0].startswith("Open items:")
    assert "decide the file format" in status
    assert "Migrate the identity file" in status
    assert "keep aliases for one release" in status


def test_w3_sessions_do_not_share_and_survive_a_switch(freeda_home):
    working.add("owner", "A", "Goal", "the migration")
    # Session B has its own empty notebook.
    assert working.load("owner", "B").is_empty()
    # Switching to B and back leaves A intact.
    working.set_session("B")
    working.set_session("A")
    assert _plan(working.load("owner", "A"))["Goal"] == ["the migration"]


def test_second_principal_has_its_own_notebook(freeda_home):
    working.add("owner", "A", "Goal", "owner secret plan")
    worked = working.load("guest", "A")
    assert worked.is_empty()
    assert "secret" not in worked.render()


# --------------------------------------------------------------------------- trim

def test_trim_drops_oldest_non_pinned_and_keeps_pinned(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_WORKING_BUDGET_CHARS", "420")
    working.add("owner", "s1", "Constraints", "PIN NEVER DROP")
    for i in range(30):
        working.add("owner", "s1", "Findings", f"finding number {i} " + "x" * 20)
    wf = working.load("owner", "s1")
    texts = [e["text"] for e in wf.entries]
    assert "PIN NEVER DROP" in texts                      # pinned survived
    assert "finding number 0 " + "x" * 20 not in texts     # oldest dropped
    assert "finding number 29 " + "x" * 20 in texts        # newest kept
    assert len(wf.render(stamp=False)) <= 420              # fits the budget


def test_pinned_alone_over_budget_is_never_dropped(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_WORKING_BUDGET_CHARS", "150")
    for i in range(12):
        working.add("owner", "s1", "Decisions", f"decision {i} " + "d" * 40)
    wf = working.load("owner", "s1")
    assert len(wf.entries) == 12  # everything is pinned; nothing trimmed


# --------------------------------------------------------------------------- update / remove

def test_update_closes_an_entry_and_can_repin(freeda_home):
    entry = working.add("owner", "s1", "Open items", "decide the format")
    assert entry["pinned"] is False
    updated = working.update("owner", "s1", entry["id"], status="done", pin=True)
    assert updated["status"] == "done" and updated["pinned"] is True
    # Confirm it persisted.
    assert working.load("owner", "s1").find(entry["id"])["status"] == "done"


def test_update_unknown_id_returns_none(freeda_home):
    assert working.update("owner", "s1", "w_zzz", text="x") is None


def test_remove_an_entry(freeda_home):
    entry = working.add("owner", "s1", "Findings", "temporary")
    assert working.remove("owner", "s1", entry["id"]) is True
    assert working.load("owner", "s1").is_empty()


# --------------------------------------------------------------------------- legacy import

def test_legacy_notebook_is_imported_once(freeda_home, tmp_path, monkeypatch):
    legacy = tmp_path / "freeda_working.md"
    legacy.write_text("# Working Memory\n<!-- session: old -->\n- first note\n- second note\n")
    monkeypatch.setenv("FREEDA_LEGACY_WORKING", str(legacy))

    count = working.import_legacy("owner", "s1")
    assert count == 2
    wf = working.load("owner", "s1")
    assert [e["text"] for e in wf.in_section("Findings")] == ["first note", "second note"]
    # The legacy file is left untouched, and a second import is a no-op.
    assert legacy.read_text().startswith("# Working Memory")
    assert working.import_legacy("owner", "s1") == 0
