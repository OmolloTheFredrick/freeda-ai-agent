"""CA8.4 form preview: a headless snapshot, planned and cached — never submitted."""
from __future__ import annotations

import os
import stat

import pytest

from freeda_app.integrations import career_browser
from freeda_core.career import profile as prof, store

FIELDS = [
    {"id": "first_name", "label": "First Name", "type": "text", "required": True},
    {"id": "email", "label": "Email", "type": "email", "required": True},
    {"id": "q1", "label": "Describe your Python work", "type": "text", "required": True},
]


class FakeBrowser:
    def __init__(self, url, fields=None, fail=False):
        self.posting_url = url
        self._fields = FIELDS if fields is None else fields
        self.fail = fail
        self.calls = []

    def open(self):
        self.calls.append("open")
        return self

    def goto(self, url):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append("goto")
        return url

    def snapshot_fields(self):
        return [dict(f) for f in self._fields]

    def close(self):
        self.calls.append("close")


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")


def _job(url="https://jobs.example.com/form", state="tailored"):
    prof.write_cv("Fred Omollo — Acme, Python")
    prof.write_prefs({"contact": {"name": "Fred Omollo", "email": "fred@example.com",
                                  "phone": "+254700000000", "location": "Nairobi, Kenya",
                                  "links": []}})
    outcome = store.upsert({"url": url, "title": "Senior Web Engineer",
                            "company": "Acme", "location": "Nairobi"})
    if state:
        store.set_state(outcome["id"], state)
    return outcome["id"]


def test_preview_snapshots_plans_and_caches(freeda_home):
    jid = _job()
    browser = FakeBrowser("https://jobs.example.com/form")
    out = career_browser.preview(jid, opener=lambda url: browser)
    assert out["ok"] is True
    assert {f["id"] for f in out["fields"]} == {"first_name", "email", "q1"}
    filled = {row["field_id"]: row["value"] for row in out["plan"]["fill"]}
    assert filled["first_name"] == "Fred" and filled["email"] == "fred@example.com"
    assert any(row["field_id"] == "q1" for row in out["plan"]["blank"])
    assert browser.calls == ["open", "goto", "close"]
    path = career_browser._form_path(jid)
    assert path.is_file() and stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_the_cache_is_reused_without_opening_a_browser(freeda_home):
    jid = _job()
    first = career_browser.preview(jid, opener=lambda url: FakeBrowser(url))
    again = career_browser.preview(jid, opener=lambda url: FakeBrowser(url, fail=True))
    assert again["ok"] is True and again["fields"] == first["fields"]


def test_refresh_rebuilds_the_cache(freeda_home):
    jid = _job()
    career_browser.preview(jid, opener=lambda url: FakeBrowser(url))
    again = career_browser.preview(jid, refresh=True,
                                   opener=lambda url: FakeBrowser(url))
    assert again["ok"] is True and again["fields"]


def test_a_failed_snapshot_is_a_result_not_a_crash(freeda_home):
    jid = _job()
    out = career_browser.preview(jid, opener=lambda url: FakeBrowser(url, fail=True))
    assert out["ok"] is False and "boom" in out["error"]


def test_linkedin_is_never_previewed(freeda_home):
    jid = _job("https://www.linkedin.com/jobs/view/1")
    out = career_browser.preview(jid, opener=lambda url: FakeBrowser(url))
    assert out["ok"] is False and out.get("manual") is True