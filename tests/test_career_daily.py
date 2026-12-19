"""The daily career run: idempotence, setup, cooling, one notice, no approvals."""
from __future__ import annotations

import asyncio
import datetime as dt
import json

import pytest

from freeda_app.runtime import approvals
from freeda_app.integrations import career_tools
from freeda_core import career
from freeda_core.career import briefing, daily, profile as prof, score

POSTINGS = [
    {"url": "https://jobs.lever.co/acme/abc", "title": "Senior Backend Engineer",
     "company": "Acme", "location": "Nairobi"},
    {"url": "https://boards.greenhouse.io/beta/jobs/9", "title": "Data Engineer",
     "company": "Beta", "location": "Remote"},
]


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    monkeypatch.setenv("FREEDA_CAREER_HOUR", "0")
    monkeypatch.setenv("FREEDA_CAREER_TZ", "Africa/Nairobi")
    # These tests are about the daily run, not the inbox; keep it off so the run
    # never reaches Gmail (other test modules load `.env` with override=True).
    monkeypatch.setenv("FREEDA_CAREER_EMAIL", "0")


@pytest.fixture
def seeded(freeda_home, monkeypatch):
    """A profile plus a canned search and scorer; captures the notices."""
    prof.write_cv("# Fred\n\nSenior Backend Engineer at Acme. Python.")
    prof.write_prefs({"titles": ["Backend Engineer"], "locations": ["Nairobi"],
                      "threshold": 50})
    monkeypatch.setattr(daily, "_search_blocking", lambda prefs, cap: list(POSTINGS))
    monkeypatch.setattr(score, "route_ready", lambda brain=score.TIER: (True, "ok"))

    async def fake_score(posting, cv, *, client=None, tier=score.TIER):
        return {"score": 80, "reasons": ["python"], "gaps": [], "red_flags": [],
                "valid": True, "error": ""}

    monkeypatch.setattr(score, "score_posting", fake_score)
    notices: list[dict] = []
    return {"notify": notices.append, "notices": notices}


def _no_approvals(monkeypatch) -> list:
    """Fail loudly if anything asks for approval during the run."""
    asked: list = []

    def boom(request, timeout=None):
        asked.append(request)
        raise AssertionError("the daily job must never open an approval card")

    monkeypatch.setattr(approvals.BROKER, "request", boom)
    return asked


def test_before_the_hour_nothing_happens(freeda_home, monkeypatch):
    _no_approvals(monkeypatch)
    monkeypatch.setenv("FREEDA_CAREER_HOUR", "23")
    six_am = dt.datetime(2026, 12, 7, 6, 0, tzinfo=daily._tz()).timestamp()
    assert daily.due(now=six_am) is False
    assert daily.maybe_run(now=six_am) is None
    assert not briefing.exists("2026-12-07")


def test_one_briefing_per_day_and_the_notice_fires_once(seeded, monkeypatch):
    _no_approvals(monkeypatch)
    first = daily.maybe_run(notify=seeded["notify"])
    assert first and first["jobs"] and first["counts"]["new"] == 2
    assert len(seeded["notices"]) == 1
    assert seeded["notices"][0]["label"] == "Career briefing: 2 new matches"

    second = daily.maybe_run(notify=seeded["notify"])
    assert second is None                      # idempotent: nothing to do
    assert len(seeded["notices"]) == 1         # and no second notice
    files = list((career.root() / "briefings").glob("*.md"))
    assert len(files) == 1
    assert "Senior Backend Engineer" in briefing.text(first["day"])


def test_a_missing_profile_writes_the_setup_briefing(freeda_home, monkeypatch):
    _no_approvals(monkeypatch)
    noticed: list[dict] = []
    result = daily.maybe_run(notify=noticed.append)
    assert result and result["setup"] is True
    assert result["counts"]["scored"] == 0
    assert "not set up yet" in briefing.text(result["day"])
    assert noticed and "0 new matches" in noticed[0]["label"]


def test_a_cooling_route_skips_scoring_with_a_note(seeded, monkeypatch):
    _no_approvals(monkeypatch)
    monkeypatch.setattr(score, "route_ready", lambda brain=score.TIER: (False, "route cooling"))
    result = daily.maybe_run(notify=seeded["notify"])
    assert result["counts"]["scored"] == 0
    assert "scoring skipped: route cooling" in result["note"]
    assert json.loads((career.root() / "briefings" /
                       f"{result['day']}.json").read_text())["route"] == "route cooling"


def test_dismissed_jobs_are_not_resurrected_by_the_run(seeded, monkeypatch):
    _no_approvals(monkeypatch)
    daily.maybe_run(notify=seeded["notify"])
    from freeda_core.career import store

    job = store.list_jobs()[0]
    store.dismiss(job["id"])
    second_day = dt.datetime(2026, 12, 8, 9, 0, tzinfo=daily._tz()).timestamp()
    result = daily.run(now=second_day, notify=seeded["notify"])
    assert result["counts"]["dismissed"] == 1
    assert store.get(job["id"])["state"] == "dismissed"


# ------------------------------------------------------------------- the tool
def _tool(action: str, **args):
    tool = career_tools.CareerBriefingTool()
    return asyncio.run(tool.execute("c1", {"action": action, **args}))


def _text(result) -> str:
    return result.content[0]["text"] if result.content else ""


def test_the_tool_builds_and_reads_a_briefing(seeded, freeda_home, monkeypatch):
    _no_approvals(monkeypatch)
    said = _text(_tool("run_now"))
    assert "Briefing written for" in said
    read = _text(_tool("get"))
    assert "Senior Backend Engineer" in read
    assert "score 80" in read


def test_the_tool_says_so_when_there_is_no_briefing(freeda_home):
    assert "No briefing" in _text(_tool("get", day="2020-01-01"))


def test_the_tool_refuses_when_the_flag_is_off(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "0")
    assert _tool("get").is_error is True
