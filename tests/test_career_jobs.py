"""``career_jobs``: listing, shortlist/dismiss, search_now, taint and the gates."""
from __future__ import annotations

import asyncio

import pytest

from freeda_app.integrations import career_tools
from freeda_app.tools import memory_file_tools
from freeda_core import access, career
from freeda_core.career import profile as prof, search, store

POSTINGS = [
    {"url": "https://jobs.lever.co/acme/abc", "title": "Backend Engineer",
     "company": "Acme", "location": "Nairobi"},
    {"url": "https://boards.greenhouse.io/beta/jobs/9", "title": "Platform Engineer",
     "company": "Beta", "location": "Remote"},
]


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    memory_file_tools.set_tainted(False)
    yield
    memory_file_tools.set_tainted(False)


def _run(action: str, **args):
    tool = career_tools.CareerJobsTool()
    return asyncio.run(tool.execute("c1", {"action": action, **args}))


def _text(result) -> str:
    return result.content[0]["text"] if result.content else ""


def _fake_search(monkeypatch, postings=POSTINGS):
    async def fake_search(query, *, num_results=10, tool=None):
        return list(postings)

    async def fake_from_prefs(prefs=None, *, per_query=10, limit=None, tool=None):
        return list(postings)[: int(limit) if limit else len(postings)]

    monkeypatch.setattr(career_tools.search, "search", fake_search)
    monkeypatch.setattr(career_tools.search, "from_prefs", fake_from_prefs)


def test_search_now_stores_postings_and_marks_the_turn_tainted(freeda_home, monkeypatch):
    _fake_search(monkeypatch)
    said = _text(_run("search_now", query="backend nairobi"))
    assert "2 posting(s): 2 new" in said
    assert "UNTRUSTED" in said
    assert store.count() == 2
    assert memory_file_tools._tainted() is True, "reading postings taints the turn"


def test_search_now_skips_known_and_dismissed(freeda_home, monkeypatch):
    _fake_search(monkeypatch)
    _run("search_now", query="x")
    job = store.list_jobs()[0]
    store.dismiss(job["id"])
    said = _text(_run("search_now", query="x"))
    assert "0 new" in said and "1 dismissed" in said
    assert store.count() == 2 and store.get(job["id"])["state"] == "dismissed"


def test_search_now_without_preferences_explains(freeda_home, monkeypatch):
    _fake_search(monkeypatch, postings=[])
    said = _text(_run("search_now"))
    assert "Set preferences first" in said


def test_list_show_shortlist_dismiss(freeda_home, monkeypatch):
    _fake_search(monkeypatch)
    _run("search_now", query="x")
    by_title = {row["title"]: row for row in store.list_jobs()}
    backend = by_title["Backend Engineer"]

    assert "Backend Engineer" in _text(_run("list"))
    assert store.get(backend["id"])["canonical_url"] in _text(_run("show", id=backend["id"]))
    assert _text(_run("shortlist", id=backend["id"])).startswith("Shortlisted")
    assert store.get(backend["id"])["state"] == "shortlisted"
    assert _text(_run("dismiss", id=backend["id"], reason="not a fit")).startswith("Dismissed")
    row = store.get(backend["id"])
    assert row["state"] == "dismissed" and row["note"] == "not a fit"
    listing = _text(_run("list"))
    assert "Backend Engineer" not in listing          # dismissed, hidden
    assert "Platform Engineer" in listing             # the other job stays
    assert _text(_run("show", id="nope")) == "No job 'nope'"


def test_missing_id_is_an_error(freeda_home):
    assert _run("show").is_error is True
    assert _run("shortlist").is_error is True


def test_a_non_owner_is_refused(freeda_home, monkeypatch):
    _fake_search(monkeypatch)
    partner = access.Principal(id="partner", name="Partner", kind="human",
                               role="partner", surface="phone", auth="token")
    with access.use(partner):
        assert _run("list").is_error is True
        assert _run("search_now", query="x").is_error is True
    assert store.count() == 0


def test_the_tool_refuses_when_the_flag_is_off(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "0")
    assert _run("list").is_error is True


def test_a_new_turn_clears_the_taint_flag(freeda_home, monkeypatch):
    _fake_search(monkeypatch)
    _run("search_now", query="x")
    assert memory_file_tools._tainted() is True
    from freeda_app.runtime import local_qwen_client

    local_qwen_client.reset_turn_taint()
    assert memory_file_tools._tainted() is False
