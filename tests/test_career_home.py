"""CA6 Home career widgets: fragments, placeholder wiring and owner actions.

Everything runs under a throwaway ``FREEDA_HOME`` (the ``freeda_home`` fixture),
so the real ``~/.freeda`` is never read or written.
"""
from __future__ import annotations

import pytest

from freeda_core import career
from freeda_core.career import briefing, store
import workspace


def _job(url: str, title: str = "Staff ML Engineer", company: str = "Northwind",
         score: int = 90, state: str = "shortlisted") -> str:
    row = store.upsert({"url": url, "title": title, "company": company,
                        "location": "Remote"})
    store.set_score(row["id"], score, ["reason one", "reason two"])
    if state != "new":
        store.set_state(row["id"], state)
    return row["id"]


def test_flag_off_shows_off_state_and_touches_nothing(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    out = workspace._career_html()
    assert "Career agent off" in out["status_span"]
    assert "No shortlisted roles yet" in out["rows"]
    assert out["badge"] == "0 shortlisted"
    assert not career.root().exists()


def test_flag_on_fragments_come_from_the_store(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/1", score=92)
    briefing.write("today", {
        "setup": False,
        "counts": {"seen": 3, "new": 4, "known": 1, "scored": 1, "cap": 40},
        "note": "",
        "jobs": [{"id": jid, "title": "Staff ML Engineer", "company": "Northwind",
                  "score": 92, "reasons": ["reason one"]}],
    })
    out = workspace._career_html()
    assert out["score"] == "92"
    assert out["arc"] == "202 220"
    assert "4 new matches" in out["count"]
    assert out["badge"] == "1 shortlisted"
    assert "Staff ML Engineer" in out["role"] and "Northwind" in out["role"]
    assert "Staff ML Engineer" in out["rows"]
    # a shortlisted job offers a dismiss action, not another shortlist
    assert 'data-career-action="dismiss"' in out["rows"]
    assert 'data-career-action="shortlist"' not in out["rows"]


def test_home_html_fills_career_placeholders(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    page = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_CAREER_" not in page
    assert 'id="career-pipeline-card"' in page
    assert 'id="careerStatusText"' in page


def test_home_html_off_state_when_flag_off(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    page = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_CAREER_" not in page
    assert "Career agent off" in page
    assert not career.root().exists()


def test_shortlist_and_dismiss_change_the_store(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/2", state="new")
    api = workspace.WorkspaceApi()
    assert api.career_shortlist(jid)["ok"] is True
    assert store.get(jid)["state"] == "shortlisted"
    assert api.career_dismiss(jid)["ok"] is True
    assert store.get(jid)["state"] == "dismissed"


def test_actions_refuse_when_flag_off(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    api = workspace.WorkspaceApi()
    res = api.career_shortlist("whatever")
    assert res["ok"] is False and "FREEDA_CAREER" in res["error"]