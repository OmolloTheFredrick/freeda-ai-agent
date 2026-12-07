"""CA6 inbox source: job-alert mail becomes de-duped leads (fake Gmail service)."""
from __future__ import annotations

import asyncio
import base64

import pytest

from freeda_core.career import inbox


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


class _Exec:
    def __init__(self, value):
        self._value = value

    def execute(self):
        return self._value


class _Messages:
    def __init__(self, listing, messages):
        self._listing, self._messages = listing, messages

    def list(self, **kwargs):
        return _Exec(self._listing)

    def get(self, **kwargs):
        return _Exec(self._messages[kwargs["id"]])


class _Users:
    def __init__(self, listing, messages):
        self._messages = _Messages(listing, messages)

    def messages(self):
        return self._messages


class _Service:
    def __init__(self, listing, messages):
        self._users = _Users(listing, messages)

    def users(self):
        return self._users


def _message(subject: str, body: str) -> dict:
    return {"payload": {"headers": [{"name": "Subject", "value": subject}],
                        "body": {"data": _b64(body)}}}


def test_scan_extracts_one_lead_and_remembers_it(freeda_home):
    url = "https://www.linkedin.com/jobs/view/4012345678/?trk=alert"
    listing = {"messages": [{"id": "m1"}]}
    messages = {"m1": _message("Zipline Senior Software Engineer",
                               f"See this job: {url}")}
    leads = asyncio.run(inbox.scan(service=_Service(listing, messages), limit=5))
    assert len(leads) == 1
    assert leads[0]["title"] == "Zipline Senior Software Engineer"
    assert leads[0]["url"].startswith("https://www.linkedin.com/jobs/view/4012345678")
    assert leads[0]["source"] == "email"
    # a second scan does not re-add the same message
    assert asyncio.run(inbox.scan(service=_Service(listing, messages), limit=5)) == []


def test_non_job_links_are_skipped(freeda_home):
    listing = {"messages": [{"id": "m2"}]}
    messages = {"m2": _message("Weekly newsletter", "Read https://example.com/blog")}
    assert asyncio.run(inbox.scan(service=_Service(listing, messages), limit=5)) == []


def test_email_source_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER_EMAIL", raising=False)
    assert inbox.enabled() is False
    monkeypatch.setenv("FREEDA_CAREER_EMAIL", "1")
    assert inbox.enabled() is True


def test_daily_pulls_email_leads_only_when_enabled(freeda_home, monkeypatch):
    from freeda_core.career import daily

    lead = {"url": "https://www.linkedin.com/jobs/view/1", "title": "Role", "source": "email"}

    async def fake_scan(*, limit=40):
        return [lead]

    monkeypatch.setattr(inbox, "scan", fake_scan)
    monkeypatch.delenv("FREEDA_CAREER_EMAIL", raising=False)
    assert daily._email_blocking(10) == []
    monkeypatch.setenv("FREEDA_CAREER_EMAIL", "1")
    assert daily._email_blocking(10) == [lead]


def test_daily_scores_from_the_stored_description(freeda_home, monkeypatch):
    from freeda_core.career import daily
    from freeda_core.career import score as score_mod

    captured = {}

    async def fake_score(posting, cv, *, client=None, tier="utility"):
        captured.update(posting)
        return {"score": 70, "reasons": [], "gaps": [], "red_flags": [], "valid": True}

    monkeypatch.setattr(score_mod, "score_posting", fake_score)
    row = {"canonical_url": "https://x/1", "title": "T", "company": "C", "location": "L",
           "description": "a stored description"}
    daily._score_blocking(row, "cv", None)
    assert captured["snippet"] == "a stored description"