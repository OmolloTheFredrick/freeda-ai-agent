"""jira_tools: the HTTP calls run off the event loop and errors map to text."""

import asyncio
import threading

import pytest

from freeda_app.integrations import jira_tools
from freeda_app.integrations.jira_tools import JiraCreateTool, JiraGetTool


class _Resp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")

    def json(self):
        return self._payload


def _env(monkeypatch):
    monkeypatch.setenv("JIRA_SITE", "example.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "owner@example.com")
    monkeypatch.setenv("JIRA_TOKEN", "dummy-token")


def test_jira_get_returns_the_issue_fields(monkeypatch):
    _env(monkeypatch)
    payload = {"fields": {
        "summary": "Ship the thing",
        "status": {"name": "In Progress"},
        "priority": {"name": "High"},
        "assignee": {"displayName": "Owner"},
        "description": None,
        "comment": {"comments": []},
    }}
    monkeypatch.setattr(jira_tools.requests, "get", lambda *a, **k: _Resp(200, payload))
    res = asyncio.run(JiraGetTool().execute("c1", {"key": "gtv-88"}))
    text = res.content[0]["text"]
    assert not res.is_error
    assert "GTV-88" in text and "Ship the thing" in text


def test_jira_get_404_is_a_text_error_not_an_exception(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(jira_tools.requests, "get", lambda *a, **k: _Resp(404))
    res = asyncio.run(JiraGetTool().execute("c1", {"key": "GTV-99"}))
    assert res.is_error and "not found" in res.content[0]["text"]


def test_jira_create_400_surfaces_the_response_body(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(jira_tools.requests, "post",
                        lambda *a, **k: _Resp(400, text="summary is required"))
    res = asyncio.run(JiraCreateTool().execute(
        "c1", {"project": "GTV", "summary": "x", "issuetype": "Task"}))
    assert res.is_error and "summary is required" in res.content[0]["text"]


def test_the_http_call_runs_off_the_event_loop_thread(monkeypatch):
    """Blocking ``requests`` inside ``async def execute`` must be offloaded:
    the call should happen on a worker thread, never the loop's own thread."""
    _env(monkeypatch)
    seen = {}

    def spy_get(*a, **k):
        seen["thread"] = threading.get_ident()
        return _Resp(404)

    monkeypatch.setattr(jira_tools.requests, "get", spy_get)
    loop_thread = {}

    async def run():
        loop_thread["id"] = threading.get_ident()
        return await JiraGetTool().execute("c1", {"key": "GTV-1"})

    asyncio.run(run())
    assert seen["thread"] != loop_thread["id"]


def test_missing_key_is_validated_before_any_http(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(jira_tools.requests, "get",
                        lambda *a, **k: pytest.fail("no http call expected"))
    res = asyncio.run(JiraGetTool().execute("c1", {"key": "  "}))
    assert res.is_error and "required" in res.content[0]["text"]
