"""One folder must show up once, even when OpenCode lists it twice.

OpenCode returns a separate project id for a folder opened as a git project and
as a bare directory, but both carry the same ``canonical`` path. The browser is
folder-oriented, so the normaliser folds those rows together (keeping every id)
instead of emitting two rows that share a React key. That collision crashed the
phone's session drawer with "Encountered two children with the same key".
"""
from __future__ import annotations

import pytest

from freeda_app.surfaces import workspace


def _rows(raw: dict) -> list[dict]:
    return workspace._OpenCodeProjectService._normalise_projects(raw)


def test_normalise_projects_folds_a_folder_listed_twice():
    rows = _rows({"projects": [
        {"id": "aaa", "canonical": "/tmp/x/demo", "vcs": "git", "time": {"active": 200}},
        {"id": "bbb", "canonical": "/tmp/x/demo", "time": {"active": 100}},
        {"id": "ccc", "canonical": "/tmp/x/other", "time": {"active": 300}},
    ]})
    assert len(rows) == 2
    paths = {r["path"] for r in rows}
    assert paths == {"/tmp/x/demo", "/tmp/x/other"}
    demo = next(r for r in rows if r["path"] == "/tmp/x/demo")
    assert demo["ids"] == ["aaa", "bbb"]
    assert demo["id"] == "aaa"
    assert demo["vcs"] == "git"
    # The most recently touched folder stays "current"; the folded row never is.
    assert next(r for r in rows if r["path"] == "/tmp/x/other")["current"] is True
    assert demo["current"] is False


def test_normalise_projects_keeps_one_row_per_folder_and_unique_ids():
    rows = _rows({"projects": [
        {"id": "aaa", "canonical": "/tmp/x/demo", "time": {"active": 5}},
        {"id": "bbb", "canonical": "/tmp/x/demo", "time": {"active": 5}},
    ]})
    assert len(rows) == 1
    assert rows[0]["ids"] == ["aaa", "bbb"]  # no id repeated


def test_normalise_sessions_matches_any_id_in_the_list():
    svc = workspace._OpenCodeProjectService
    raw = {"data": [
        {"id": "s1", "projectID": "aaa", "title": "A", "time": {"updated": 1}},
        {"id": "s2", "projectID": "bbb", "title": "B", "time": {"updated": 2}},
        {"id": "s3", "projectID": "zzz", "title": "C", "time": {"updated": 3}},
    ]}
    assert [s["id"] for s in svc._normalise_sessions(raw, "aaa")] == ["s1"]
    # A comma-joined list is how the folded project asks for all its folder's ids.
    assert [s["id"] for s in svc._normalise_sessions(raw, "aaa,bbb")] == ["s2", "s1"]
    # No project filter still returns every session.
    assert [s["id"] for s in svc._normalise_sessions(raw, "")] == ["s3", "s2", "s1"]


def test_normalise_sessions_hides_subagent_children():
    """A child session (a subagent run) carries a ``parentID`` and is hidden.

    Listing it invited the reader to open it, which linked the child and moved
    the conversation's OpenCode session pointer onto a read-only run (see
    ``docs/INCIDENTS.md`` 001).
    """
    svc = workspace._OpenCodeProjectService
    raw = {"data": [
        {"id": "root", "projectID": "aaa", "title": "Root", "time": {"updated": 3}},
        {"id": "child", "projectID": "aaa", "title": "Explore", "agent": "explore",
         "parentID": "root", "time": {"updated": 4}},
        {"id": "snake", "project_id": "aaa", "parent_id": "root",
         "title": "Snake", "time": {"updated": 5}},
        {"id": "plain", "projectID": "aaa", "title": "Plain", "time": {"updated": 1}},
    ]}
    assert [s["id"] for s in svc._normalise_sessions(raw, "aaa")] == ["root", "plain"]


class _FakeService:
    def __init__(self, rows: list[dict], sessions: list[dict] | None = None):
        self.rows = rows
        self.sessions = sessions or []
        self.asked: list[str] = []

    def list_projects(self) -> dict:
        return {"projects": self.rows}

    def list_sessions(self, project_id: str = "") -> dict:
        self.asked.append(project_id)
        return {"sessions": self.sessions}


def test_bridge_list_projects_folds_and_keeps_ids(monkeypatch):
    from freeda_app.runtime import code_backend
    from freeda_app.bridges import mobile_bridge as mb

    fake = _FakeService([
        {"id": "aaa", "ids": ["aaa", "bbb"], "name": "demo", "path": "/tmp/x/demo"},
    ])
    monkeypatch.setattr(mb, "_project_service", lambda: fake)
    monkeypatch.setattr(code_backend, "workdir", lambda: "/tmp/nowhere")
    monkeypatch.setattr(code_backend, "settings", lambda: {"conversations": {}})

    out = mb.list_projects()["projects"]
    assert len(out) == 1
    assert out[0]["ids"] == ["aaa", "bbb"]
    assert out[0]["path"] == "/tmp/x/demo"


def test_bridge_project_sessions_asks_every_id(monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.surfaces import workspace

    fake = _FakeService([], sessions=[{"id": "s1", "title": "A"}])
    monkeypatch.setattr(mb, "_project_service", lambda: fake)
    monkeypatch.setattr(workspace, "weave_code_conversations", lambda data, folder: None)

    mb.project_sessions("aaa", "/tmp/x/demo", ids="aaa,bbb")
    assert fake.asked == ["aaa,bbb"]
    # Falling back to the single id still works (an older phone that sends none).
    fake.asked.clear()
    mb.project_sessions("aaa", "/tmp/x/demo")
    assert fake.asked == ["aaa"]


def test_open_project_session_refuses_a_child_session(monkeypatch):
    """Opening a subagent session must not link it and move the pointer."""
    from freeda_app.runtime import code_backend
    from freeda_app.bridges import mobile_bridge as mb

    class _Svc:
        def session_transcript(self, session_id):
            return {"ok": True, "parentID": "ses_parent", "items": []}

        def native_rows(self, messages):
            return []

        def cached_messages(self, session_id):
            return []

    monkeypatch.setattr(mb, "_project_service", lambda: _Svc())
    adopted: list = []
    monkeypatch.setattr(code_backend, "adopt",
                        lambda *a, **k: adopted.append(a) or ("c", False))

    with pytest.raises(ValueError):
        mb.open_project_session("ses_child", "/tmp/x/demo")
    assert adopted == []
