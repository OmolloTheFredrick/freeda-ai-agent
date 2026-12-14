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


def test_writes_are_supported_but_gated():
    # send/draft/reply/apply are handled; only genuinely unknown actions are not.
    assert set(m365_mail.WRITES) == {"send", "draft", "reply", "send_bulk", "apply"}


class _Decision:
    def __init__(self, approved=True, reason="ok"):
        self.approved = approved
        self.reason = reason
        self.option = ""
        self.answers = {}


def _patch_approval(monkeypatch, approved=True):
    cards = []

    def fake(**kw):
        cards.append(kw)
        return _Decision(approved=approved, reason="no" if not approved else "ok")

    monkeypatch.setattr(m365_mail.approvals, "request_approval", fake)
    return cards


def _patch_transport(monkeypatch):
    calls = []
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: (calls.append((tool, args)), "RESULT")[1])
    return calls


_SEND = {"action": "send", "to": "a@b.c", "subject": "Hi", "body": "hello"}


def test_send_confirms_then_sends(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    out = _run(m365_mail.OutlookMail().execute("c", dict(_SEND)))
    assert _text(out) == "RESULT"
    assert calls and calls[0][0] == "o365_send_mail"
    assert calls[0][1]["to"] == ["a@b.c"] and "hello" in calls[0][1]["body"]


def test_send_is_refused_without_approval(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=False)
    calls = _patch_transport(monkeypatch)
    out = _run(m365_mail.OutlookMail().execute("c", dict(_SEND)))
    assert "Not sent" in _text(out) and calls == []


def test_send_without_a_recipient_errors(m365_on):
    out = _run(m365_mail.OutlookMail().execute(
        "c", {"action": "send", "subject": "Hi", "body": "x"}))
    assert out.is_error and "'to' is required" in _text(out)


def test_draft_is_created_without_a_card(m365_on, monkeypatch):
    cards = _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    _run(m365_mail.OutlookMail().execute(
        "c", {"action": "draft", "to": "a@b.c", "subject": "Hi", "body": "x"}))
    assert calls == [("o365_create_mail_draft", calls[0][1])] and cards == []


def test_reply_confirms_then_sends(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    _run(m365_mail.OutlookMail().execute(
        "c", {"action": "reply", "message_id": "m1", "body": "thanks"}))
    assert calls and calls[0][0] == "o365_reply_to_mail"
    assert calls[0][1]["email_id"] == "m1"


def test_apply_confirms_then_acts(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    out = _run(m365_mail.OutlookMail().execute(
        "c", {"action": "apply", "op": "read", "message_ids": ["m1", "m2"]}))
    assert [t for t, _ in calls] == ["o365_flag_mail_read", "o365_flag_mail_read"]
    assert _text(out).startswith("Read 2")


def test_apply_is_refused_without_approval(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=False)
    calls = _patch_transport(monkeypatch)
    out = _run(m365_mail.OutlookMail().execute(
        "c", {"action": "apply", "op": "trash", "message_ids": ["m1"]}))
    assert "Not sent" in _text(out) and calls == []


def test_unsupported_apply_op_errors(m365_on):
    out = _run(m365_mail.OutlookMail().execute(
        "c", {"action": "apply", "op": "star", "message_ids": ["m1"]}))
    assert out.is_error and "supports" in _text(out)


def test_thread_is_not_supported(m365_on):
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "thread", "thread_id": "t"}))
    assert out.is_error and "conversation" in _text(out)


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


def test_profile_uses_check_connection(m365_on, monkeypatch):
    calls = []
    monkeypatch.setattr(m365_session, "call_text",
                        lambda tool, args: (calls.append(tool), "ME")[1])
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "profile"}))
    assert calls == ["o365_check_connection"] and _text(out) == "ME"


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


def test_send_with_account_outlook_routes_to_outlook(m365_on, monkeypatch):
    import email_tool

    tool = email_tool.EmailTool()
    seen = {}

    class _Stub:
        async def execute(self, call_id, args):
            seen.update(args)
            return ToolResult.text("OK")

    monkeypatch.setattr(tool, "_outlook_backend", lambda: _Stub())
    out = _run(tool.execute("c", {"action": "send", "account": "outlook",
                                  "to": "a@b.c", "subject": "x", "body": "y"}))
    assert _text(out) == "OK" and seen.get("action") == "send"


def test_send_bulk_with_account_outlook_routes_to_outlook(m365_on, monkeypatch):
    import email_tool

    tool = email_tool.EmailTool()
    seen = {}

    class _Stub:
        async def execute(self, call_id, args):
            seen.update(args)
            return ToolResult.text("OK")

    monkeypatch.setattr(tool, "_outlook_backend", lambda: _Stub())
    out = _run(tool.execute("c", {"action": "send_bulk", "account": "outlook",
                                  "messages": [{"to": "a@b.c", "subject": "x", "body": "y"}]}))
    assert _text(out) == "OK"
    assert seen.get("action") == "send_bulk"          # the backend handles it now
    assert seen.get("messages")[0]["to"] == "a@b.c"


# ---------------------------------------------------------------------------
# Bulk send (the Outlook backend)
# ---------------------------------------------------------------------------
_BULK = {"action": "send_bulk", "messages": [
    {"to": "a@b.c", "subject": "One", "body": "first"},
    {"to": "d@e.f", "subject": "Two", "body": "second"},
]}


def test_bulk_send_confirms_then_sends_each(m365_on, monkeypatch):
    cards = _patch_approval(monkeypatch, approved=True)
    calls = _patch_transport(monkeypatch)
    out = _run(m365_mail.OutlookMail().execute("c", dict(_BULK)))
    assert [t for t, _ in calls] == ["o365_send_mail", "o365_send_mail"]
    assert calls[0][1]["to"] == ["a@b.c"] and calls[1][1]["to"] == ["d@e.f"]
    assert len(cards) == 1                       # one card for the whole batch
    assert _text(out).startswith("Sent 2 Outlook")


def test_bulk_send_is_refused_without_approval(m365_on, monkeypatch):
    _patch_approval(monkeypatch, approved=False)
    calls = _patch_transport(monkeypatch)
    out = _run(m365_mail.OutlookMail().execute("c", dict(_BULK)))
    assert calls == [] and "Not sent" in _text(out)


def test_bulk_send_needs_messages(m365_on):
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "send_bulk"}))
    assert out.is_error and "messages" in _text(out)


def test_bulk_send_caps_the_batch(m365_on):
    msgs = [{"to": f"x{i}@y.z", "subject": "s", "body": "b"}
            for i in range(m365_mail._MAX_BULK + 1)]
    out = _run(m365_mail.OutlookMail().execute("c", {"action": "send_bulk", "messages": msgs}))
    assert out.is_error and "split the batch" in _text(out)
