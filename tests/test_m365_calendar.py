"""The calendar tool reading the Microsoft 365 calendars (one common place).

No live call: the MCP launcher is a placeholder path and ``m365_session.call_text``
is stubbed. The local agenda writes to a throwaway calendar file.
"""
from __future__ import annotations

import asyncio

import pytest

import calendar_tools
import m365_session


@pytest.fixture()
def m365_on(tmp_path, monkeypatch):
    key = tmp_path / "token.json"
    key.write_text("{}")
    monkeypatch.setenv(m365_session.ENV_FLAG, "1")
    monkeypatch.setenv(m365_session.TOKEN_ENV, str(key))
    monkeypatch.setenv(m365_session.BIN_ENV, "/bin/echo")
    return key


@pytest.fixture(autouse=True)
def _calendar_file(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))


def _run(coro):
    return asyncio.run(coro)


def _text(result):
    return result.content[0]["text"]


def _patch_transport(monkeypatch):
    calls = []
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: (calls.append((tool, args)), f"<{tool}>")[1])
    return calls


def test_source_defaults_to_all():
    assert calendar_tools._source({}) == "all"
    assert calendar_tools._source({"source": "outlook"}) == "outlook"
    assert calendar_tools._source({"source": "nope"}) == "all"


def test_range_for_today_is_iso_dates():
    start, end = calendar_tools._range_for("today", {})
    assert len(start) == 10 and len(end) == 10 and start[4] == "-" and end[4] == "-"


def test_calendars_refused_when_off(monkeypatch):
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    out = _run(calendar_tools.CalendarTool().execute("c", {"action": "calendars"}))
    assert out.is_error and "off" in _text(out)


def test_calendars_lists_m365(m365_on, monkeypatch):
    calls = _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute("c", {"action": "calendars"}))
    assert calls == [("o365_list_calendars", {})]
    assert "Microsoft 365 calendars:" in _text(out)


def test_today_all_merges_local_and_outlook(m365_on, monkeypatch):
    calls = _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute("c", {"action": "today"}))
    text = _text(out)
    assert "Today:" in text and "Outlook:" in text
    assert calls and calls[0][0] == "o365_get_events"
    assert calls[0][1]["start_date"] and calls[0][1]["end_date"]


def test_today_outlook_only(m365_on, monkeypatch):
    _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute(
        "c", {"action": "today", "source": "outlook"}))
    text = _text(out)
    assert "Outlook:" in text and "Today:" not in text


def test_today_all_is_local_only_when_off(monkeypatch):
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    calls = _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute("c", {"action": "today"}))
    assert "Outlook:" not in _text(out) and calls == []


def test_outlook_source_refused_when_off(monkeypatch):
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    out = _run(calendar_tools.CalendarTool().execute(
        "c", {"action": "today", "source": "outlook"}))
    assert out.is_error and "off" in _text(out)


def test_non_owner_is_refused(m365_on, monkeypatch):
    import freeda_core.access as access

    class _Guest:
        role = "guest"

    monkeypatch.setattr(access, "effective", lambda: _Guest())
    out = _run(calendar_tools.CalendarTool().execute("c", {"action": "calendars"}))
    assert out.is_error and "owner-only" in _text(out)


# ---------------------------------------------------------------------------
# The read layer's formatting
# ---------------------------------------------------------------------------
def test_events_text_formats_lines_without_the_body(m365_on, monkeypatch):
    import json

    import m365_calendar

    payload = {"events": [{
        "subject": "Standup", "start_time": "2026-12-11 13:30:00",
        "end_time": "2026-12-11 14:00:00", "location": "Room 1",
        "is_online_meeting": True, "body": "<html>secret</html>",
    }]}
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: json.dumps(payload))
    text = m365_calendar.events_text("2026-12-11", "2026-12-11")
    assert "Standup" in text and "Room 1" in text and "Teams" in text
    assert "–" in text  # start–end
    assert "secret" not in text  # the HTML body is never shown


def test_calendars_text_formats_names(m365_on, monkeypatch):
    import json

    import m365_calendar

    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: json.dumps([{"name": "Calendar"}, {"name": "Holidays"}]))
    text = m365_calendar.calendars_text()
    assert "- Calendar" in text and "- Holidays" in text
