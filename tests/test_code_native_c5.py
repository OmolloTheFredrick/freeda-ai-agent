"""Phase C5 tests: archive ingestion of native code-task (sub-agent) runs.

Spec §22 C5 / §11.2 / §22.6: a native ``code_task`` runs a coding agent as a
sub-agent. Its work must land in the archive as a **hidden** session whose
``parent`` is the spawning session, with the brief, a redacted tool turn per
tool that ran and the outcome, so recall can find what a task did while the
workspace never lists it.
"""
from __future__ import annotations

import asyncio

import pytest

from freeda_app.tools import code_task_tools
from freeda_app.runtime import freeda_sessions
from freeda_app.tools import memory_file_tools
from freeda_core import access, archive, session_model

from test_code_native import _DummyClient, _FakeAdapter, _repo, _text, _wire


@pytest.fixture(autouse=True)
def _reset_task_state():
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    code_task_tools._HOST["client"] = None
    code_task_tools._PARENT["turn"] = None
    memory_file_tools.set_tainted(False)
    yield
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    memory_file_tools.set_tainted(False)


@pytest.fixture
def _home(freeda_home, monkeypatch):
    """Archive and the session index under the temp home (never the real one)."""
    monkeypatch.setattr(freeda_sessions, "INDEX_PATH",
                        freeda_home / "sessions.json")
    return freeda_home


class _SessionClient(_DummyClient):
    """A live client whose turn belongs to a named PyClaw session."""

    class _Session:
        session_id = "b672cce290a0"

    _current_turn_session = _Session()


def _run(tmp_path, monkeypatch, adapter, brief="do the thing", client=None):
    repo = _repo(tmp_path)
    _wire(monkeypatch, repo, adapter, client=client or _SessionClient())
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(
            code_task_tools.CodeTaskTool().execute("call-1", {"brief": brief}))
    task = next(iter(code_task_tools._TASKS.values()))
    return task, _text(out)


# --------------------------------------------------------------------------- #
# the run is ingested as a hidden session with a parent
# --------------------------------------------------------------------------- #
def test_run_is_ingested_hidden_with_parent(_home, tmp_path, monkeypatch):
    task, out = _run(tmp_path, monkeypatch,
                     _FakeAdapter(text="renamed the staging folder"))
    assert "status=complete" in out
    session = f"code-{task.id}"

    assert archive.count_turns("owner", session) == 2
    entry = freeda_sessions.record(session)
    assert session_model.is_hidden(entry)
    assert session_model.kind_of(entry) == session_model.KIND_INTERNAL
    assert session_model.visibility_of(entry) == session_model.VISIBILITY_HIDDEN
    assert entry["parent"] == "b672cce290a0"
    assert entry["principal"] == "owner"


def test_search_reaches_the_run_and_marks_it_hidden(_home, tmp_path, monkeypatch):
    task, _ = _run(tmp_path, monkeypatch, _FakeAdapter(text="staging folder is clean"),
                   brief="rename the staging folder")
    hits = archive.search("owner", "staging folder")
    assert hits, "the sub-agent run must be recallable"
    assert all(hit["hidden"] for hit in hits)
    assert f"code-{task.id}" in {hit["session"] for hit in hits}


def test_brief_and_result_are_user_and_assistant_turns(_home, tmp_path, monkeypatch):
    task, _ = _run(tmp_path, monkeypatch, _FakeAdapter(text="42 files changed"),
                   brief="count the files")
    rows = archive.read_range("owner", f"code-{task.id}")
    by_role = {row["role"]: row["content"] for row in rows}
    assert by_role["user"] == "count the files"
    assert "42 files" in by_role["assistant"]


def test_tool_turns_are_ingested_and_redacted(_home, tmp_path, monkeypatch):
    adapter = _FakeAdapter(
        text="done", tools=("code_read",),
        events=(("tool_start", {"name": "code_read", "args": {"path": "a.py"}}),
                ("tool_end", {"name": "code_read",
                              "result": "token sk-abcdef0123456789ABCDEF"})))
    task, _ = _run(tmp_path, monkeypatch, adapter, brief="read a.py")
    rows = archive.read_range("owner", f"code-{task.id}")
    sources = [row["source"] for row in rows]
    assert "tool:code_read" in sources
    blob = "\n".join(row["content"] for row in rows)
    assert "sk-abcdef0123456789ABCDEF" not in blob
    assert "[REDACTED:api_key]" in blob


def test_a_tainted_run_ingests_tainted_rows(_home, tmp_path, monkeypatch):
    task, _ = _run(tmp_path, monkeypatch,
                   _FakeAdapter(text="fetched", tools=("webfetch",)),
                   brief="look it up")
    rows = archive.read_range("owner", f"code-{task.id}")
    assert rows and all(row["tainted"] for row in rows)


def test_ingestion_is_idempotent(_home, tmp_path, monkeypatch):
    task, _ = _run(tmp_path, monkeypatch, _FakeAdapter(text="done"))
    session = f"code-{task.id}"
    before = archive.count_turns("owner", session)
    code_task_tools._ingest_task(task, access.OWNER_LOCAL)
    assert archive.count_turns("owner", session) == before


def test_ingestion_is_skipped_when_archive_disabled(_home, tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_ARCHIVE", "0")
    task, _ = _run(tmp_path, monkeypatch, _FakeAdapter(text="done"))
    assert archive.count_turns("owner", f"code-{task.id}") == 0
    assert freeda_sessions.record(f"code-{task.id}") == {}


def test_parent_is_empty_without_a_live_session(_home, tmp_path, monkeypatch):
    task, _ = _run(tmp_path, monkeypatch, _FakeAdapter(text="done"),
                   client=_DummyClient())
    assert task.parent == ""
    assert freeda_sessions.record(f"code-{task.id}")["parent"] is None
