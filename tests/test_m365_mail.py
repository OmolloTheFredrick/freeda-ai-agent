"""The Outlook account in the ``email`` tool: gating, routing and the transport.

No live call: the MCP launcher is a placeholder path (so ``available()`` is true
without spawning), and ``m365_session.call_text`` is stubbed.
"""
from __future__ import annotations

import asyncio

import pytest

from pyclaw.agents.types import ToolResult

import m365_mail
import m365_session


@pytest.fixture()
def m365_on(tmp_path, monkeypatch):
    key = tmp_path / "token.json"
    key.write_text("{}")
    monkeypatch.setenv(m365_session.ENV_FLAG, "1")
    monkeypatch.setenv(m365_session.TOKEN_ENV, str(key))
    monkeypatch.setenv(m365_session.BIN_ENV, "/bin/echo")
    return key


def _run(coro):
    return asyncio.run(coro)


def _text(result):
    return result.content[0]["text"]


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------
def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    assert m365_session.enabled() is False


def test_available_needs_a_keyfile_and_a_launcher(tmp_path, monkeypatch):
    monkeypatch.setenv(m365_session.TOKEN_ENV, str(tmp_path / "nope.json"))
    monkeypatch.setenv(m365_session.BIN_ENV, "/bin/echo")
    assert m365_session.available() is False
    key = tmp_path / "token.json"
    key.write_text("{}")
    monkeypatch.setenv(m365_session.TOKEN_ENV, str(key))
    assert m365_session.available() is True


def test_params_point_at_the_keyfile_and_clean_env(m365_on, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/leaked")
    monkeypatch.setenv("PYTHONHOME", "/leaked2")
    params = m365_session._params()
    assert "--keyfile" in params.args and str(m365_on) in params.args
    assert "--permission-level" in params.args
    assert "PYTHONPATH" not in params.env and "PYTHONHOME" not in params.env


# ---------------------------------------------------------------------------
# The read-only backend
# ---------------------------------------------------------------------------
def test_off_flag_refuses(m365_on, monkeypatch):
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "search"}))
    assert out.is_error and "off" in _text(out)


def test_writes_are_not_available_yet(m365_on):
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "send"}))
    assert out.is_error and "not support" in _text(out)


def test_non_owner_is_refused(m365_on, monkeypatch):
    import freeda_core.access as access

    class _Guest:
        role = "guest"

    monkeypatch.setattr(access, "effective", lambda: _Guest())
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "search"}))
    assert out.is_error and "owner-only" in _text(out)


def test_search_routes_to_graph(m365_on, monkeypatch):
    calls = []
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: (calls.append((tool, args)), "ROWS")[1])
    out = _run(m365_mail.OutlookMail().execute(
        "c", {"action": "search", "query": "invoice", "max_results": 3}))
    assert _text(out) == "ROWS"
    assert calls == [("o365_search_mail", {"query": "invoice", "limit": 3})]


def test_empty_search_lists_the_inbox(m365_on, monkeypatch):
    calls = []
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: (calls.append(tool), "ROWS")[1])
    _run(m365_mail.OutlookMail().execute("c", {"action": "search"}))
    assert calls == ["o365_list_mail"]


def test_read_uses_the_graph_email_id(m365_on, monkeypatch):
    calls = []
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: (calls.append((tool, args)), "BODY")[1])
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "read", "message_id": "AAMk"}))
    assert calls == [("o365_get_mail", {"email_id": "AAMk", "body_format": "text"})]
    assert _text(out) == "BODY"


# ---------------------------------------------------------------------------
# Wiring into the email tool
# ---------------------------------------------------------------------------
def test_providers_lists_outlook(m365_on):
    import email_providers

    assert "outlook" in email_providers.availability()


def test_account_outlook_routes_to_the_outlook_backend(m365_on, monkeypatch):
    import email_tool

    tool = email_tool.EmailTool()
    seen = {}

    class _Stub:
        async def execute(self, call_id, args):
            seen.update(args)
            return ToolResult.text("OK")

    monkeypatch.setattr(tool, "_outlook_backend", lambda: _Stub())
    out = _run(tool.execute("c", {"action": "search", "account": "outlook", "query": "x"}))
    assert _text(out) == "OK"
    assert seen.get("account") == "outlook" and seen.get("action") == "search"


def test_default_account_is_gmail(monkeypatch):
    import email_tool

    tool = email_tool.EmailTool()
    calls = []

    class _Stub:
        async def execute(self, call_id, args):
            calls.append(args.get("action"))
            return ToolResult.text("OK")

    monkeypatch.setattr(tool, "_gmail", _Stub())
    _run(tool.execute("c", {"action": "search", "query": "x"}))
    assert calls == ["search"]


def test_recipient_stays_on_gmail(monkeypatch):
    import email_tool

    tool = email_tool.EmailTool()
    calls = []

    class _Gmail:
        async def execute(self, call_id, args):
            calls.append("gmail:" + str(args.get("action")))
            return ToolResult.text("OK")

    class _Outlook:
        async def execute(self, call_id, args):
            calls.append("outlook:" + str(args.get("action")))
            return ToolResult.text("OK")

    monkeypatch.setattr(tool, "_gmail", _Gmail())
    monkeypatch.setattr(tool, "_outlook_backend", lambda: _Outlook())
    _run(tool.execute("c", {"action": "recipient", "account": "outlook", "name": "Jane"}))
    assert calls == ["gmail:recipient"]
