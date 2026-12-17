"""The daily brief's clocked refresh, Home notification and reminders (DB5).

Model-free and network-free: every source is injected. The master flag
``FREEDA_DAILY_BRIEF`` and the three capability flags are pinned off so a
developer's ``.env`` cannot leak in, and each test turns on only what it checks.
"""
from __future__ import annotations

import datetime as _dt
from zoneinfo import ZoneInfo

import pytest

from freeda_core import brief, notifications, reminders


def _eat(year=2026, month=12, day=16, hour=9) -> float:
    return _dt.datetime(year, month, day, hour, 0, tzinfo=ZoneInfo("Africa/Nairobi")).timestamp()


def _sources(**over):
    base = {
        "approvals": lambda: {"actions": 2, "proposals": 3, "total": 5},
        "inbox": lambda: {"count": 3, "items": [], "error": ""},
        "calendar": lambda: {"count": 2, "first": "10:30"},
        "career": lambda: {"ready": True, "matches": 5, "new": 5,
                           "top": "Senior AI Engineer @ TechCorp (9.2)", "drafts": 3},
        "reflection": lambda: {"ready": True, "turns": 14, "learned": "", "open": 2},
    }
    base.update(over)
    return base


@pytest.fixture(autouse=True)
def _flags_off(monkeypatch):
    for name in ("FREEDA_DAILY_BRIEF", brief.ENV_REFRESH,
                 brief.ENV_REFRESH_INTERVAL, brief.ENV_NOTIFY, brief.ENV_REMINDERS):
        monkeypatch.delenv(name, raising=False)
    yield


# ---------------------------------------------------------------------------
# Flags
# ---------------------------------------------------------------------------
def test_capabilities_need_the_master_flag(monkeypatch):
    monkeypatch.setenv(brief.ENV_REFRESH, "1")
    monkeypatch.setenv(brief.ENV_NOTIFY, "1")
    monkeypatch.setenv(brief.ENV_REMINDERS, "1")
    assert brief.refresh_enabled() is False
    assert brief.notify_enabled() is False
    assert brief.reminders_enabled() is False
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    assert brief.refresh_enabled() is True
    assert brief.notify_enabled() is True
    assert brief.reminders_enabled() is True


def test_loop_interval_and_refresh_clamp(monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    assert brief.loop_interval() == 900                     # refresh off -> the old 15 min
    monkeypatch.setenv(brief.ENV_REFRESH, "1")
    assert brief.loop_interval() == brief.DEFAULT_REFRESH_INTERVAL
    monkeypatch.setenv(brief.ENV_REFRESH_INTERVAL, "10")
    assert brief.refresh_interval() == brief.MIN_REFRESH_INTERVAL
    monkeypatch.setenv(brief.ENV_REFRESH_INTERVAL, "nope")
    assert brief.refresh_interval() == brief.DEFAULT_REFRESH_INTERVAL


# ---------------------------------------------------------------------------
# Fingerprint
# ---------------------------------------------------------------------------
def test_fingerprint_ignores_timestamps():
    a = brief.compose(now=_eat(hour=9), sources=_sources())
    b = brief.compose(now=_eat(hour=11), sources=_sources())
    assert brief.fingerprint(a) == brief.fingerprint(b)
    c = brief.compose(now=_eat(hour=9), sources=_sources(
        approvals=lambda: {"actions": 0, "proposals": 0, "total": 0}))
    assert brief.fingerprint(c) != brief.fingerprint(a)


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------
def test_refresh_off_by_default(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources())
    assert brief.refresh(now=_eat(hour=10), sources=_sources()) is None


def test_refresh_before_the_hour_and_without_a_file(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    monkeypatch.setenv(brief.ENV_REFRESH, "1")
    assert brief.refresh(now=_eat(hour=7), sources=_sources()) is None   # before the hour
    assert brief.refresh(now=_eat(hour=9), sources=_sources()) is None   # no file yet


def test_refresh_rewrites_only_when_content_changed(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    monkeypatch.setenv(brief.ENV_REFRESH, "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources())
    # Same content: a no-op.
    assert brief.refresh(now=_eat(hour=10), sources=_sources()) is None
    # A source moved: it rewrites.
    updated = brief.refresh(
        now=_eat(hour=10),
        sources=_sources(approvals=lambda: {"actions": 1, "proposals": 0, "total": 1}))
    assert updated is not None
    saved = brief.read(day="2026-12-16")
    assert "1 waiting" in saved["text"]


# ---------------------------------------------------------------------------
# Flag-off regression: nothing new happens
# ---------------------------------------------------------------------------
def test_master_flag_off_writes_and_capabilities_stay_quiet(freeda_home, monkeypatch):
    assert brief.maybe_run(now=_eat(hour=9), sources=_sources()) is None   # brief off
    assert brief.refresh(now=_eat(hour=10), sources=_sources()) is None
    assert reminders.items() == []
    assert notifications.items() == []


def test_no_capability_flags_changes_nothing(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    written = brief.maybe_run(now=_eat(hour=9), sources=_sources())
    assert written is not None
    assert reminders.items() == []                         # no reminder flag
    assert notifications.items() == []                     # no notify flag
    assert brief.refresh(now=_eat(hour=12), sources=_sources()) is None


# ---------------------------------------------------------------------------
# Home notification
# ---------------------------------------------------------------------------
def test_notify_adds_one_home_notification(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    monkeypatch.setenv(brief.ENV_NOTIFY, "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources())
    items = notifications.items()
    assert len(items) == 1
    assert items[0]["source"] == "brief" and items[0]["title"] == "Daily brief"
    # A refresh that changes content does not add a second notification.
    brief.refresh(now=_eat(hour=10),
                  sources=_sources(approvals=lambda: {"actions": 1, "proposals": 0, "total": 1}))
    assert len(notifications.items()) == 1


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------
def test_reminders_add_once_and_dedupe(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    monkeypatch.setenv(brief.ENV_REMINDERS, "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources())          # approvals total 5
    rows = reminders.items()
    assert len(rows) == 1
    assert "5 waiting" in rows[0]["text"]
    assert rows[0]["source"] == "brief:2026-12-16:approvals"
    # A refresh with the same content adds nothing more.
    assert brief.refresh(now=_eat(hour=10), sources=_sources()) is None
    assert len(reminders.items()) == 1


def test_no_reminder_when_nothing_needs_action(freeda_home, monkeypatch):
    monkeypatch.setenv(brief.ENV_FLAG, "1")
    monkeypatch.setenv(brief.ENV_REMINDERS, "1")
    brief.maybe_run(now=_eat(hour=9), sources=_sources(
        approvals=lambda: {"actions": 0, "proposals": 0, "total": 0}))
    assert reminders.items() == []
