"""Google Calendar (CAL2): the read layer, the `calendar` tool source, the Home widget.

No live call: the Calendar v3 service is scripted, the same way
``tests/test_m365_calendar.py`` stubs the MCP transport.
"""
from __future__ import annotations

import asyncio

import pytest

from freeda_app.tools import calendar_tools
from freeda_app.integrations import gmail_client
from freeda_app.integrations import google_calendar
from freeda_app.surfaces import workspace


@pytest.fixture(autouse=True)
def _calendar_file(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))


# ---------------------------------------------------------------------------
# Flag
# ---------------------------------------------------------------------------
def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv(google_calendar.ENV_FLAG, raising=False)
    assert google_calendar.enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_flag_accepts_true_words(monkeypatch, value):
    monkeypatch.setenv(google_calendar.ENV_FLAG, value)
    assert google_calendar.enabled() is True


# ---------------------------------------------------------------------------
# Fake Calendar v3 service
# ---------------------------------------------------------------------------
class _Exec:
    def __init__(self, value):
        self._value = value

    def execute(self):
        return self._value


class _Events:
    def __init__(self, response, seen):
        self._response, self._seen = response, seen

    def list(self, **kwargs):
        self._seen.append(kwargs)
        if isinstance(self._response, Exception):
            raise self._response
        return _Exec(self._response)


class _Service:
    def __init__(self, response, seen):
        self._events = _Events(response, seen)

    def events(self):
        return self._events


def _event(**overrides):
    row = {"id": "e1", "summary": "Standup",
           "start": {"dateTime": "2026-12-15T09:00:00+03:00"},
           "end": {"dateTime": "2026-12-15T09:30:00+03:00"}}
    row.update(overrides)
    return row


def test_fetch_queries_the_day_and_expands_recurrences():
    seen = []
    svc = _Service({"items": [_event(location="Room 1", hangoutLink="https://meet/x")]}, seen)
    rows, error = google_calendar.fetch_events("2026-12-15", "2026-12-15", limit=5, service=svc)
    assert error == ""
    assert rows[0]["subject"] == "Standup"
    assert rows[0]["location"] == "Room 1"
    assert rows[0]["meet"] is True
    assert rows[0]["all_day"] is False
    assert rows[0]["start"] > 0
    call = seen[0]
    assert call["calendarId"] == "primary"
    assert call["singleEvents"] is True and call["orderBy"] == "startTime"
    assert call["timeMin"].endswith("T00:00:00") or "T00:00:00" in call["timeMin"]
    assert "T23:59:59" in call["timeMax"]


def test_fetch_parses_an_all_day_event():
    svc = _Service({"items": [_event(start={"date": "2026-12-15"}, end={"date": "2026-12-16"},
                                     summary="Holiday")]}, [])
    rows, error = google_calendar.fetch_events("2026-12-15", "2026-12-15", service=svc)
    assert error == "" and rows[0]["all_day"] is True
    assert rows[0]["subject"] == "Holiday"


def test_fetch_never_raises():
    svc = _Service(RuntimeError("calendar api down"), [])
    rows, error = google_calendar.fetch_events("2026-12-15", "2026-12-15", service=svc)
    assert rows == [] and "calendar api down" in error


def test_events_text_lists_rows(monkeypatch):
    monkeypatch.setattr(google_calendar, "fetch_events",
                        lambda s, e, limit=50: ([{"subject": "Standup", "start": 1000,
                                                 "end": 2800, "all_day": False,
                                                 "location": "Room 1", "meet": True}], ""))
    text = google_calendar.events_text("2026-12-15", "2026-12-15")
    assert "Standup" in text and "Room 1" in text and "Google Meet" in text


def test_line_shows_the_day_only_when_it_is_not_today():
    import time

    far = int(time.time()) + 3 * 86400
    line = google_calendar._line({"subject": "Later", "start": far, "end": far + 3600,
                                  "all_day": False, "location": "", "meet": False})
    assert time.strftime("%a %d %b", time.localtime(far)) in line   # the day is shown
    today = int(time.time()) + 3600
    line_today = google_calendar._line({"subject": "Soon", "start": today,
                                        "end": today + 600, "all_day": False,
                                        "location": "", "meet": False})
    assert time.strftime("%a %d %b", time.localtime(today)) not in line_today


def test_available_uses_the_calendar_scope(monkeypatch):
    monkeypatch.setattr(gmail_client, "calendar_configured", lambda: True)
    assert google_calendar.available() is True
    monkeypatch.setattr(gmail_client, "calendar_configured", lambda: False)
    assert google_calendar.available() is False


def test_calendar_scopes_ok_requires_the_scope(monkeypatch):
    monkeypatch.setattr(gmail_client, "token_scopes", lambda: set(gmail_client.SCOPES))
    assert gmail_client.calendar_scopes_ok() is False
    monkeypatch.setattr(gmail_client, "token_scopes",
                        lambda: set(gmail_client.ALL_SCOPES))
    assert gmail_client.calendar_scopes_ok() is True


# ---------------------------------------------------------------------------
# The `calendar` tool's Google source
# ---------------------------------------------------------------------------
def _run_tool(args):
    return asyncio.run(calendar_tools.CalendarTool().execute("c1", args))


def _text(result):
    return result.content[0]["text"]


def test_source_accepts_google():
    assert calendar_tools._source({"source": "google"}) == "google"


def test_google_source_reads_its_events(monkeypatch):
    monkeypatch.setattr(google_calendar, "enabled", lambda: True)
    monkeypatch.setattr(google_calendar, "available", lambda: True)
    monkeypatch.setattr(google_calendar, "events_text", lambda s, e: "Standup · 09:00")
    out = _text(_run_tool({"action": "today", "source": "google"}))
    assert "Standup" in out


def test_google_off_is_reported(monkeypatch):
    monkeypatch.setattr(google_calendar, "enabled", lambda: False)
    out = _text(_run_tool({"action": "today", "source": "google"}))
    assert "FREEDA_GOOGLE_CALENDAR" in out


def test_google_write_is_refused():
    out = _text(_run_tool({"action": "add", "source": "google", "title": "X"}))
    assert "read-only" in out


def test_all_skips_google_when_it_is_off(monkeypatch):
    monkeypatch.setattr(google_calendar, "enabled", lambda: False)
    out = _text(_run_tool({"action": "today", "source": "all"}))
    assert "Google:" not in out


# ---------------------------------------------------------------------------
# The Home Calendar & Meetings widget
# ---------------------------------------------------------------------------
def test_home_calendar_shows_google_rows(monkeypatch):
    import time

    now = int(time.time())
    monkeypatch.setattr(google_calendar, "enabled", lambda: True)
    monkeypatch.setattr(google_calendar, "available", lambda: True)
    monkeypatch.setattr(google_calendar, "fetch_events",
                        lambda s, e, limit=50: ([{"id": "g1", "subject": "Google Sync",
                                                 "start": now, "end": now + 1800,
                                                 "all_day": False, "location": "",
                                                 "meet": True}], ""))
    workspace._google_calendar_fetch()
    out = workspace._calendar_html()
    assert "Google Sync" in out["rows"]
    assert ">Google</span>" in out["rows"]


def test_home_calendar_adds_nothing_when_google_is_off(monkeypatch):
    monkeypatch.setattr(google_calendar, "enabled", lambda: False)
    out = workspace._calendar_html()
    assert ">Google</span>" not in out["rows"]