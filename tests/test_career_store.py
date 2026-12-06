"""The career job store: dedupe, modes and state.

Everything runs under a throwaway ``FREEDA_HOME`` (the ``freeda_home`` fixture)
so the real ``~/.freeda`` is never touched.
"""
from __future__ import annotations

import os
import stat

import pytest

from freeda_core import career
from freeda_core.career import store


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")


def _posting(url: str, title="Backend Engineer", company="Acme", location="Nairobi",
             **extra):
    return {"url": url, "title": title, "company": company, "location": location,
            **extra}


def test_files_are_private(freeda_home):
    store.upsert(_posting("https://boards.greenhouse.io/acme/jobs/1"))
    assert stat.S_IMODE(os.stat(career.root()).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(store.db_path()).st_mode) == 0o600


def test_canonical_url_drops_tracking_and_keeps_job_ids():
    assert store.canonical_url(
        "https://Boards.Greenhouse.io/acme/jobs/1?utm_source=x&gh_jid=9#top"
    ) == "https://boards.greenhouse.io/acme/jobs/1?gh_jid=9"
    assert store.canonical_url("") == ""
    with pytest.raises(ValueError):
        store.upsert({"title": "no url"})


def test_the_same_url_with_tracking_is_one_row(freeda_home):
    first = store.upsert(_posting("https://jobs.lever.co/acme/abc?utm_medium=email"))
    second = store.upsert(_posting("https://jobs.lever.co/acme/abc"))
    assert first["created"] is True
    assert second["created"] is False
    assert second["id"] == first["id"]
    assert store.count() == 1


def test_the_second_key_catches_a_cross_posted_role(freeda_home):
    first = store.upsert(_posting("https://jobs.lever.co/acme/abc"))
    second = store.upsert(_posting("https://boards.greenhouse.io/acme/jobs/9"))
    assert second["created"] is False
    assert second["id"] == first["id"]
    assert store.count() == 1


def test_a_different_role_is_a_new_row(freeda_home):
    store.upsert(_posting("https://jobs.lever.co/acme/abc"))
    other = store.upsert(_posting("https://jobs.lever.co/acme/xyz", title="Data Engineer"))
    assert other["created"] is True and store.count() == 2


def test_a_dismissed_job_never_comes_back(freeda_home):
    job = store.upsert(_posting("https://jobs.lever.co/acme/abc"))
    assert store.dismiss(job["id"], "not a fit") is True
    again = store.upsert(_posting("https://jobs.lever.co/acme/abc"))
    assert again["created"] is False and again["dismissed"] is True
    row = store.get(job["id"])
    assert row["state"] == "dismissed" and row["note"] == "not a fit"
    # It is hidden from the default list but reachable when asked for.
    assert store.list_jobs() == []
    assert [j["id"] for j in store.list_jobs(state="dismissed")] == [job["id"]]


def test_scores_and_list_filters(freeda_home):
    low = store.upsert(_posting("https://jobs.lever.co/acme/1", title="Junior Dev"))
    high = store.upsert(_posting("https://jobs.lever.co/acme/2", title="Staff Dev"))
    store.set_score(low["id"], 20, ["ok"])
    store.set_score(high["id"], 88, ["strong match", "senior"])
    assert [j["id"] for j in store.list_jobs(min_score=50)] == [high["id"]]
    assert store.list_jobs()[0]["id"] == high["id"]          # best score first
    assert store.get(high["id"])["reasons"] == ["strong match", "senior"]


def test_state_transitions_and_validation(freeda_home):
    job = store.upsert(_posting("https://jobs.lever.co/acme/abc"))
    assert store.set_state(job["id"], "shortlisted") is True
    assert store.get(job["id"])["state"] == "shortlisted"
    assert store.set_state("nope", "shortlisted") is False
    with pytest.raises(ValueError):
        store.set_state(job["id"], "not-a-state")
    with pytest.raises(ValueError):
        store.list_jobs(state="not-a-state")


def test_seen_ids_and_counts(freeda_home):
    a = store.upsert(_posting("https://jobs.lever.co/acme/1"))
    store.upsert(_posting("https://jobs.lever.co/acme/2", title="Other"))
    assert store.seen_ids() == {a["id"]} | {store.list_jobs()[0]["id"]}
    assert store.count() == 2
    store.dismiss(a["id"])
    assert store.count(state="dismissed") == 1
