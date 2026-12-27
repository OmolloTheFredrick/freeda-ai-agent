"""The daily brief: composition, the loop's writer, the Home card and the tool.

No network and no model call: every source is injected or stubbed. The flag
``FREEDA_DAILY_BRIEF`` is off unless a test turns it on.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import types
from zoneinfo import ZoneInfo

import pytest

from freeda_app.tools import brief_tools
from freeda_core import access, brief, paths


def _eat(year=2026, month=12, day=16, hour=9) -> float:
    return _dt.datetime(year, month, day, hour, 0, tzinfo=ZoneInfo("Africa/Nairobi")).timestamp()


def _sources(**over):
    base = {
        "approvals": lambda: {"actions": 2, "proposals": 3, "total": 5},
        "inbox": lambda: {"count": 3, "items": [], "error": ""},
        "calendar": lambda: {"count": 2, "first": "10:30"},
        "career": lambda: {"ready": True, "matches": 5, "new": 5,
                           "top": "Senior AI Engineer @ TechCorp (9.2)", "drafts": 3},
        "reflection": lambda: {"ready": True, "turns": 14, "learned": "Pin mcp<2",
                               "open": 2},
    }
    base.update(over)
    return base


@pytest.fixture(autouse=True)
def _brief_off(monkeypatch):
    monkeypatch.delenv("FREEDA_DAILY_BRIEF", raising=False)
    monkeypatch.delenv("FREEDA_BRIEF_HOUR", raising=False)
    yield


# ---------------------------------------------------------------------------
# Flag / hour
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_enabled_true_words(monkeypatch, value):
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", value)
    assert brief.enabled() is True


def test_enabled_off_by_default(monkeypatch):
    monkeypatch.delenv("FREEDA_DAILY_BRIEF", raising=False)
    assert brief.enabled() is False


def test_scheduled_hour_default_and_clamp(monkeypatch):
    monkeypatch.delenv("FREEDA_BRIEF_HOUR", raising=False)
    assert brief.scheduled_hour() == 8
    monkeypatch.setenv("FREEDA_BRIEF_HOUR", "99")
    assert brief.scheduled_hour() == 23
    monkeypatch.setenv("FREEDA_BRIEF_HOUR", "nope")
    assert brief.scheduled_hour() == 8


# ---------------------------------------------------------------------------
# Composition and render
# ---------------------------------------------------------------------------
def test_compose_uses_the_injected_sources():
    data = brief.compose(now=_eat(2026, 12, 16, 9), sources=_sources())
    assert data["day"] == "2026-12-16"
    assert data["approvals"]["total"] == 5
    assert data["calendar"]["first"] == "10:30"
    assert "5 waiting" in data["headline"]


def test_render_has_the_four_lines():
    text = brief.render(brief.compose(now=_eat(2026, 12, 16, 9), sources=_sources()))
    assert "**Approvals:** 5 waiting (2 actions, 3 proposals)." in text
    assert "**Inbox:** 3 priority threads awaiting review." in text
    assert "**Calendar:** 2 sessions today, the first at 10:30." in text
    assert "**Yesterday's Reflection:** 14 turns." in text
    assert "Career Discovery" not in text


def test_calendar_failure_is_surfaced_not_hidden():
    text = brief.render(brief.compose(now=_eat(2026, 12, 16, 9), sources=_sources(
        calendar=lambda: {"count": 0, "first": "", "error": "Google"})))
    assert "**Calendar:** unavailable (Google)." in text


def test_the_brief_has_no_career_line():
    """The demo drops the career line; a career source does not reappear in the text."""
    text = brief.render(brief.compose(now=_eat(2026, 12, 16, 9), sources=_sources(
        career=lambda: {"ready": True, "matches": 0, "new": 4, "top": "", "drafts": 1})))
    assert "Career Discovery" not in text
    assert "matches today" not in text


def test_render_degrades_per_section():
    data = brief.compose(now=_eat(2026, 12, 16, 9), sources=_sources(
        inbox=lambda: {"count": 0, "items": [], "error": "boom"},
        career=lambda: {"ready": False, "new": 0, "top": "", "drafts": 0},
        reflection=lambda: {"ready": False, "turns": 0, "learned": "", "open": 0}))
    text = brief.render(data)
    assert "unavailable" in text
    assert "none saved" in text


# ---------------------------------------------------------------------------
# The writer
# ---------------------------------------------------------------------------
def test_approvals_section_reads_cards_and_proposals(monkeypatch):
    from freeda_app.runtime import approvals
    from freeda_core import mem

    monkeypatch.setattr(approvals.BROKER, "pending_count", lambda: 2, raising=False)
    monkeypatch.setattr(mem, "proposed", lambda *a, **k: [1, 2, 3])
    assert brief._section_approvals() == {"actions": 2, "proposals": 3, "total": 5}


def test_pending_count_tracks_a_live_request():
    import threading

    from freeda_app.runtime import approvals

    broker = approvals.ApprovalBroker()
    seen = {}
    broker.set_sink(lambda payload: (seen.__setitem__("id", payload["id"]), True)[1])

    def worker():
        broker.request(approvals.ApprovalRequest(title="t"), timeout=3.0)

    thread = threading.Thread(target=worker)
    thread.start()
    for _ in range(200):
        if broker.pending_count():
            break
        import time as _t

        _t.sleep(0.01)
    assert broker.pending_count() == 1
    broker.resolve(seen["id"], approved=True)
    thread.join(3)
    assert broker.pending_count() == 0


def test_maybe_run_off_is_none(freeda_home):
    assert brief.maybe_run(now=_eat(), sources=_sources()) is None


def test_maybe_run_before_the_hour_is_none(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    assert brief.maybe_run(now=_eat(hour=5), sources=_sources()) is None


def test_maybe_run_writes_once_and_notifies(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    notices = []
    data = brief.maybe_run(now=_eat(hour=9), notify=notices.append, sources=_sources())
    assert data is not None
    target = paths.principal_root("owner") / "briefs" / "2026-12-16.md"
    assert target.is_file() and target.stat().st_mode & 0o777 == 0o600
    assert "Daily brief" in target.read_text()
    sidecar = json.loads(
        (paths.principal_root("owner") / "briefs" / "2026-12-16.json").read_text())
    assert sidecar["day"] == "2026-12-16"
    assert notices and notices[0]["source"] == "brief"
    # A second call the same day is a no-op.
    assert brief.maybe_run(now=_eat(hour=11), sources=_sources()) is None


def test_maybe_run_survives_a_failing_source(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")

    def boom():
        raise RuntimeError("nope")

    assert brief.maybe_run(now=_eat(hour=9), sources=_sources(inbox=boom)) is not None


def test_read_round_trips(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources())
    saved = brief.read(day="2026-12-16")
    assert saved and "Daily brief" in saved["text"]
    assert brief.read(day="2026-12-17") is None


# ---------------------------------------------------------------------------
# The read-back tool
# ---------------------------------------------------------------------------
def _run(coro):
    return asyncio.run(coro)


def test_brief_tool_reads_the_saved_brief(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources())
    result = _run(brief_tools.BriefGetTool().execute("c1", {"day": "2026-12-16"}))
    assert "Daily brief" in result.content[0]["text"]


def test_brief_tool_no_brief(freeda_home):
    result = _run(brief_tools.BriefGetTool().execute("c1", {"day": "2026-12-17"}))
    assert "No brief saved" in result.content[0]["text"]


def test_brief_tool_is_owner_only(monkeypatch):
    monkeypatch.setattr(brief_tools.access, "current",
                        lambda: types.SimpleNamespace(role="partner"))
    result = _run(brief_tools.BriefGetTool().execute("c1", {}))
    assert result.is_error and "private to the owner" in result.content[0]["text"]


def test_brief_tool_is_registered():
    assert brief_tools.BriefGetTool.name == "brief"


# ---------------------------------------------------------------------------
# The Home card
# ---------------------------------------------------------------------------
def _write_today_brief() -> None:
    """Write a minimal brief for the real local day (home card reads 'today')."""
    day = brief.local_day()
    paths.write_private(
        paths.principal_root("owner") / "briefs" / f"{day}.md",
        "# Daily brief — test\n\n- **Career Discovery:** 5 new matches. "
        "Top: Senior AI Engineer @ TechCorp (9.2).\n")


def _write_structured_brief() -> None:
    """Write today's brief with full sections (bullets/rows need real values)."""
    day = brief.local_day()
    data = brief.compose(sources=_sources())
    data["day"] = day
    paths.write_private(paths.principal_root("owner") / "briefs" / f"{day}.md",
                        brief.render(data))
    paths.write_private(paths.principal_root("owner") / "briefs" / f"{day}.json",
                        json.dumps(data))


def test_brief_lines_shared_wording():
    rows = dict(brief.brief_lines(brief.compose(now=_eat(hour=9), sources=_sources())))
    assert rows["Approvals"] == "5 waiting (2 actions, 3 proposals)."
    assert rows["Inbox"] == "3 priority threads awaiting review."
    assert rows["Calendar"] == "2 sessions today, the first at 10:30."


def test_home_bullets_html_renders_the_brief(freeda_home, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    _write_structured_brief()
    html = workspace._brief_bullets_html()
    assert "Your brief for today is ready (" in html
    assert "4 items" in html
    assert "Senior AI Engineer @ TechCorp (9.2)" not in html


def test_home_bullets_html_empty_without_the_flag(freeda_home, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.delenv("FREEDA_DAILY_BRIEF", raising=False)
    assert workspace._brief_bullets_html() == ""


def test_approvals_counts_use_live_data(monkeypatch):
    from freeda_app.runtime import approvals
    from freeda_app.surfaces import workspace
    from freeda_core import mem

    monkeypatch.setattr(approvals.BROKER, "pending_count", lambda: 2, raising=False)
    monkeypatch.setattr(mem, "proposed", lambda *a, **k: [1, 2, 3])
    assert workspace._approvals_counts() == {"actions": 2, "weekly": 3, "plan": 0,
                                             "ihsan": 0}


def test_home_card_is_empty_without_the_flag(freeda_home, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.delenv("FREEDA_DAILY_BRIEF", raising=False)
    assert workspace._brief_card_html() == ""


def test_home_card_renders_the_saved_brief(freeda_home, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    _write_today_brief()
    card = workspace._brief_card_html()
    assert "Daily brief" in card and "Senior AI Engineer" in card


def test_home_page_fills_every_marker(tmp_path, freeda_home, monkeypatch):
    import re

    from freeda_app.surfaces import workspace

    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    monkeypatch.setenv("FREEDA_DAILY_BRIEF", "1")
    _write_today_brief()
    page = workspace.WorkspaceApi().home_html()
    assert not re.findall(r"<!--FREEDA_[A-Z0-9_]+-->", page)
    assert "Daily brief" in page
    assert "window.__freedaBriefHtml" in page       # the design card is wired
    assert "window.__freedaApprovals" in page       # the approvals placeholder is wired
    assert "across 3 projects" not in page          # the design's mock brief is gone
