"""CA6 link paste: a URL is fetched, scored and added exactly once."""
from __future__ import annotations

import asyncio

import pytest

from freeda_core.career import link, store
from freeda_core.career import score as score_mod

URL = "https://job-boards.greenhouse.io/canonical_managed_posts/jobs/8371053?gh_src=x"


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")


def _fake_fetch(url):
    return {"url": url, "title": "Senior Software Engineer - Digital Workplace",
            "company": "Canonical", "location": "Nairobi, Kenya",
            "snippet": "Build Go services and APIs.", "source": "link"}


class _FakeExa:
    def __init__(self, text="Build Go services and APIs. Full description."):
        self.text = text

    async def execute(self, call_id, args):
        class _Result:
            is_error = False
            content = [{"type": "text", "text": "Build Go services and APIs. Full description."}]
        return _Result()


def test_extract_prefers_jsonld():
    html = ('<script type="application/ld+json">{"@type":"JobPosting",'
            '"title":"Backend Engineer","hiringOrganization":{"name":"Acme"},'
            '"jobLocation":{"address":{"addressLocality":"Nairobi"}},'
            '"description":"<p>Do work</p>"}</script>')
    posting = link.extract("https://x/1", html)
    assert (posting["title"], posting["company"], posting["location"]) == (
        "Backend Engineer", "Acme", "Nairobi")
    assert "Do work" in posting["snippet"]


def test_extract_falls_back_to_og_and_title():
    html = ('<html><head><meta property="og:title" content="Staff Engineer"/>'
            '<title>Job Application for Staff Engineer at Northwind</title>'
            '<meta property="og:description" content="Remote - Europe"/></head>'
            '<body><p>Build things.</p></body></html>')
    posting = link.extract("https://x/2", html)
    assert posting["title"] == "Staff Engineer"
    assert posting["company"] == "Northwind"
    assert posting["location"] == "Remote - Europe"
    assert "Build things" in posting["snippet"]


def test_extract_cleans_a_greenhouse_board_token_company():
    html = ('<html><head><meta property="og:title" content="Senior Software Engineer"/>'
            '<title>Job Application for Senior Software Engineer at Canonical_managed_posts</title>'
            '<meta property="og:description" content="Nairobi, Kenya"/></head></html>')
    posting = link.extract("https://x/3", html)
    assert posting["company"] == "Canonical"
    assert posting["location"] == "Nairobi, Kenya"


def test_add_creates_scores_and_briefs(freeda_home, monkeypatch):
    async def fake_score(posting, cv, *, client=None, tier="utility"):
        return {"score": 88, "reasons": ["Go", "APIs"], "gaps": [], "red_flags": [],
                "valid": True, "route": "test"}

    monkeypatch.setattr(score_mod, "score_posting", fake_score)
    row = asyncio.run(link.add(URL, http=_fake_fetch, fetch_tool=_FakeExa()))
    assert row["title"] == "Senior Software Engineer - Digital Workplace"
    assert row["company"] == "Canonical"
    assert row["score"] == 88
    assert row["state"] == "briefed"
    assert "Full description" in (row.get("description") or "")  # Exa text persisted

    again = asyncio.run(link.add(URL, http=_fake_fetch, fetch_tool=_FakeExa()))
    assert again["id"] == row["id"]
    assert store.count() == 1  # dedupe by canonical URL


def test_add_rejects_a_blank_url(freeda_home):
    with pytest.raises(ValueError):
        asyncio.run(link.add("", http=_fake_fetch))