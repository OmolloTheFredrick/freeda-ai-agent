"""The calendar tool reading the Microsoft 365 calendars (one common place).

No live call: the MCP launcher is a placeholder path and ``m365_session.call_text``
is stubbed. The local agenda writes to a throwaway calendar file.
"""
from __future__ import annotations

import asyncio

import pytest

from freeda_app.tools import calendar_tools
from freeda_app.integrations import m365_session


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

    from freeda_app.integrations import m365_calendar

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


def test_line_shows_the_day_only_when_it_is_not_today():
    import time

    from freeda_app.integrations import m365_calendar

    far = int(time.time()) + 3 * 86400
    row = {"subject": "Later", "start": far, "end": far + 1800, "all_day": False,
           "location": "", "teams": False}
    assert time.strftime("%a %d %b", time.localtime(far)) in m365_calendar._line(row)
    today = int(time.time()) + 3600
    row_today = {"subject": "Soon", "start": today, "end": today + 600,
                 "all_day": False, "location": "", "teams": False}
    assert time.strftime("%a %d %b", time.localtime(today)) not in m365_calendar._line(row_today)


def test_calendars_text_formats_names(m365_on, monkeypatch):
    import json

    from freeda_app.integrations import m365_calendar

    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: json.dumps([{"name": "Calendar"}, {"name": "Holidays"}]))
    text = m365_calendar.calendars_text()
    assert "- Calendar" in text and "- Holidays" in text


# ---------------------------------------------------------------------------
# Outlook event writes (card-gated)
# ---------------------------------------------------------------------------
class _Decision:
    def __init__(self, approved=True, reason="ok"):
        self.approved = approved
        self.reason = reason


def _patch_approval(monkeypatch, approved=True):
    from freeda_app.runtime import approvals

    cards = []

    def fake(**kw):
        cards.append(kw)
        return _Decision(approved=approved, reason="no" if not approved else "ok")

    monkeypatch.setattr(approvals, "request_approval", fake)
    return cards


_ADD = {"action": "add", "source": "outlook", "title": "Sync", "start": "2026-12-12 10:00"}


def test_outlook_add_confirms_then_creates(m365_on, monkeypatch):
    cards = _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute("c", dict(_ADD)))
    assert calls and calls[0][0] == "o365_create_event"
    assert calls[0][1]["subject"] == "Sync" and "start" in calls[0][1]
    assert len(cards) == 1 and not out.is_error


def test_outlook_add_refused_without_approval(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=False)
    calls = _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute("c", dict(_ADD)))
    assert "Not added" in _text(out) and calls == []


def test_outlook_add_needs_a_title(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=True)
    out = _run(calendar_tools.CalendarTool().execute(
        "c", {"action": "add", "source": "outlook", "start": "2026-12-12 10:00"}))
    assert out.is_error and "title" in _text(out)


def test_outlook_edit_confirms_then_updates(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    out = _run(calendar_tools.CalendarTool().execute(
        "c", {"action": "edit", "source": "outlook", "id": "EV1", "title": "Renamed"}))
    assert calls and calls[0][0] == "o365_update_event"
    assert calls[0][1]["event_id"] == "EV1" and calls[0][1]["subject"] == "Renamed"


def test_outlook_delete_is_not_available(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=True)
    out = _run(calendar_tools.CalendarTool().execute(
        "c", {"action": "delete", "source": "outlook", "id": "EV1"}))
    assert out.is_error and "delete" in _text(out).lower()


def test_outlook_write_refused_when_off(monkeypatch):
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    out = _run(calendar_tools.CalendarTool().execute("c", dict(_ADD)))
    assert out.is_error and "off" in _text(out)


# ---------------------------------------------------------------------------
# The Home calendar widget
# ---------------------------------------------------------------------------
def _reset_cal_cache():
    from freeda_app.surfaces import workspace

    with workspace._OUTLOOK_CAL_LOCK:
        workspace._OUTLOOK_CAL_CACHE.update(
            {"at": 0.0, "rows": [], "error": "", "status": "cold"})


def test_home_widget_merges_outlook_events(m365_on, monkeypatch):
    import time

    from freeda_app.integrations import m365_calendar as cal
    from freeda_app.surfaces import workspace

    _reset_cal_cache()
    monkeypatch.setattr(m365_session, "available", lambda: True)
    now = int(time.time())
    monkeypatch.setattr(cal, "fetch_events", lambda s, e, limit=50: ([{
        "id": "e1", "subject": "Standup", "start": now, "end": now + 1800,
        "all_day": False, "location": "Room 1", "teams": True}], ""))
    workspace._outlook_calendar_fetch()
    page = workspace.WorkspaceApi().home_html()
    assert "Standup" in page and ">Outlook<" in page
    assert "<!--FREEDA_CALENDAR_REFRESH-->" not in page
    assert 'id="cal-state" hidden data-refresh="0"' in page
    _reset_cal_cache()


def test_home_widget_has_no_outlook_rows_when_off(monkeypatch):
    from freeda_app.surfaces import workspace

    _reset_cal_cache()
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    page = workspace.WorkspaceApi().home_html()
    assert ">Outlook<" not in page
    assert "<!--FREEDA_CALENDAR_REFRESH-->" not in page
