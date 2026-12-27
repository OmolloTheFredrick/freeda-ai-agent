"""M0: the legacy working_memory_* aliases map onto the new working tools."""
from __future__ import annotations

import asyncio

from freeda_core import working


def _text(result) -> str:
    return result.content[0]["text"]


def test_working_memory_add_maps_to_findings(freeda_home, capsys):
    from freeda_app.tools.working_tools import WorkingMemoryAddTool

    working.set_session("s1")
    result = asyncio.run(WorkingMemoryAddTool().execute("c", {"line": "a legacy note"}))
    assert "appended" in _text(result)
    # Logged as deprecated.
    assert "legacy tool working_memory_add" in capsys.readouterr().out

    wf = working.load("owner", "s1")
    assert [e["text"] for e in wf.in_section("Findings")] == ["a legacy note"]
    assert wf.in_section("Findings")[0]["source"] == "legacy"


def test_alias_content_matches_the_new_api(freeda_home):
    from freeda_app.tools.working_tools import WorkingMemoryAddTool

    working.set_session("s1")
    asyncio.run(WorkingMemoryAddTool().execute("c", {"line": "same text"}))
    alias_entries = working.load("owner", "s1").entries

    working.clear("owner", "s2")
    working.add("owner", "s2", "Findings", "same text", source="legacy")
    new_entries = working.load("owner", "s2").entries

    # Same section/text/source; ids differ only because they are random.
    keys = ("section", "text", "pinned", "source", "status", "kind")
    assert [{k: e[k] for k in keys} for e in alias_entries] == \
           [{k: e[k] for k in keys} for e in new_entries]


def test_working_memory_get_reads_the_notebook(freeda_home):
    from freeda_app.tools.working_tools import WorkingMemoryGetTool

    working.set_session("s1")
    working.add("owner", "s1", "Goal", "ship M0")
    result = asyncio.run(WorkingMemoryGetTool().execute("c", {}))
    assert "ship M0" in _text(result)


def test_working_memory_clear_empties_only_its_session(freeda_home):
    from freeda_app.tools.working_tools import WorkingMemoryClearTool

    working.add("owner", "A", "Goal", "keep me")
    working.add("owner", "B", "Goal", "drop me")
    working.set_session("B")
    asyncio.run(WorkingMemoryClearTool().execute("c", {}))
    assert working.load("owner", "B").is_empty()
    assert [e["text"] for e in working.load("owner", "A").entries] == ["keep me"]


def test_working_done_archives_then_clears(freeda_home):
    from freeda_app.tools.working_tools import WorkingDoneTool

    working.set_session("s1")
    working.add("owner", "s1", "Goal", "wrap the task up")
    working.add("owner", "s1", "Decisions", "archive, do not delete")
    result = asyncio.run(WorkingDoneTool().execute("c", {}))
    text = _text(result)
    assert "Task closed." in text
    assert "archived to" in text
    assert working.load("owner", "s1").is_empty()
    archive = working.working_dir("owner") / "archive"
    assert list(archive.glob("s1-*.md"))


def test_new_tools_add_and_get(freeda_home):
    from freeda_app.tools.working_tools import WorkingAddTool, WorkingGetTool

    working.set_session("s1")
    asyncio.run(WorkingAddTool().execute(
        "c", {"section": "Constraints", "text": "no secrets in prompts"}))
    result = asyncio.run(WorkingGetTool().execute("c", {"section": "Constraints"}))
    assert "no secrets in prompts" in _text(result)
