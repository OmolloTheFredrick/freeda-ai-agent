"""A mode change with a live session is confirmed before it applies.

The card is what stops a turn from being recorded in an open project session,
or continued in a resumed chat transcript, from another mode without the owner
noticing (the poisoning this fix follows). Everything runs against a throwaway
``FREEDA_HOME`` and stubbed assistant.
"""
from __future__ import annotations

import types

import pytest


@pytest.fixture
def assistant_stub(monkeypatch):
    from freeda_app.runtime import assistant

    monkeypatch.setattr(assistant, "get_modes",
                        lambda: {"code": False, "work": True, "brain": False})
    monkeypatch.setattr(assistant, "set_modes", lambda *args: None)
    return assistant


@pytest.fixture
def api(freeda_home, assistant_stub, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    inst = workspace.WorkspaceApi()
    # No live provider client: the resumed-chat anchor stays off unless a test
    # supplies one, so these tests never touch the real session state.
    monkeypatch.setattr(inst, "_client", lambda: None)
    return inst


class _ResumedChat:
    """A client whose owner has a chat transcript resumed."""

    def has_resumed_session(self) -> bool:
        return True


def test_no_open_session_switches_without_a_card(api, monkeypatch):
    from freeda_app.runtime import approvals

    asked = []
    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(approvals, "request_approval",
                        lambda **kw: asked.append(kw) or True)

    assert api.set_mode("code") == {"ok": True, "mode": "code"}
    assert asked == []


def test_open_session_deny_keeps_the_previous_mode(api, monkeypatch):
    from freeda_app.runtime import approvals
    from freeda_app.runtime import code_backend

    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(code_backend, "read_turns", lambda conv: [
        {"role": "user", "content": "wire the mobile gateway"}])
    cards = []
    monkeypatch.setattr(approvals, "request_approval",
                        lambda **kw: cards.append(kw) or False)

    api._open_conv = "c-1-abc"
    api._set_mode("code")

    assert api.set_mode("chat") == {"ok": False, "mode": "code"}
    assert api._mode == "code"
    assert cards and cards[0]["kind"] == "mode_change"
    assert cards[0]["title"] == "Changing mode with a project session open"
    assert "wire the mobile gateway" in cards[0]["meta"][1]["value"]


def test_open_session_approve_switches(api, monkeypatch):
    from freeda_app.runtime import approvals

    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(approvals, "request_approval", lambda **kw: True)

    api._open_conv = "c-1-abc"
    api._set_mode("code")

    assert api.set_mode("chat") == {"ok": True, "mode": "chat"}
    assert api._mode == "chat"


def test_a_missing_card_sink_does_not_wedge_the_switch(api, monkeypatch):
    from freeda_app.runtime import approvals

    monkeypatch.setattr(approvals, "has_sink", lambda: False)

    def _boom(**kw):  # pragma: no cover - must not be reached
        raise AssertionError("no card should be requested without a sink")

    monkeypatch.setattr(approvals, "request_approval", _boom)
    api._open_conv = "c-1-abc"
    api._set_mode("code")

    assert api.set_mode("chat") == {"ok": True, "mode": "chat"}


# --------------------------------------------------------------------------- resumed chat

def test_resumed_chat_deny_keeps_the_previous_mode(api, monkeypatch):
    from freeda_app.runtime import approvals

    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    cards = []
    monkeypatch.setattr(approvals, "request_approval",
                        lambda **kw: cards.append(kw) or False)
    monkeypatch.setattr(api, "_client", lambda: _ResumedChat())
    api._chat_title = "M-PESA reconciliation"
    api._set_mode("chat")

    assert api.set_mode("code") == {"ok": False, "mode": "chat"}
    assert api._mode == "chat"
    assert cards and cards[0]["kind"] == "mode_change"
    assert cards[0]["title"] == "Changing mode with a chat session resumed"
    assert "M-PESA reconciliation" in cards[0]["message"]
    assert cards[0]["meta"][1] == {"label": "Resumed chat",
                                   "value": "M-PESA reconciliation"}


def test_resumed_chat_approve_switches(api, monkeypatch):
    from freeda_app.runtime import approvals

    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(approvals, "request_approval", lambda **kw: True)
    monkeypatch.setattr(api, "_client", lambda: _ResumedChat())
    api._set_mode("chat")

    assert api.set_mode("code") == {"ok": True, "mode": "code"}
    assert api._mode == "code"


def test_resumed_chat_wins_over_the_open_project_conversation(api, monkeypatch):
    from freeda_app.runtime import approvals
    from freeda_app.runtime import code_backend

    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(code_backend, "read_turns", lambda conv: [
        {"role": "user", "content": "project title that must not be named"}])
    cards = []
    monkeypatch.setattr(approvals, "request_approval",
                        lambda **kw: cards.append(kw) or True)
    monkeypatch.setattr(api, "_client", lambda: _ResumedChat())
    api._open_conv = "c-1-abc"
    api._chat_title = "M-PESA reconciliation"
    api._set_mode("chat")

    assert api.set_mode("code") == {"ok": True, "mode": "code"}
    assert cards[0]["title"] == "Changing mode with a chat session resumed"
    assert cards[0]["meta"][1]["value"] == "M-PESA reconciliation"


def test_chat_anchor_falls_back_to_the_resumed_attribute(api, monkeypatch):
    """A client without the accessor still anchors on ``_resumed``."""
    monkeypatch.setattr(api, "_client",
                        lambda: types.SimpleNamespace(_resumed="/tmp/x.jsonl"))
    assert api._chat_session_resumed() is True
    monkeypatch.setattr(api, "_client",
                        lambda: types.SimpleNamespace(_resumed=None))
    assert api._chat_session_resumed() is False


def test_new_session_clears_the_chat_anchor(api, monkeypatch):
    monkeypatch.setattr(api, "_client",
                        lambda: types.SimpleNamespace(reset_session=lambda: []))
    api._chat_title = "M-PESA reconciliation"
    api._open_conv = "c-1-abc"

    api.new_session()

    assert api._chat_title == "" and api._open_conv == ""


# --------------------------------------------------------------------------- client accessor

def test_has_resumed_session_tracks_resume_and_unpin(monkeypatch, freeda_home,
                                                     tmp_path):
    from freeda_app.runtime import local_qwen_client as lqc

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    target = sessions / "freeda-opencode.jsonl"
    target.write_text("", encoding="utf-8")
    fake_agent = types.SimpleNamespace(
        SESSION_DIR=sessions,
        SessionManager=types.SimpleNamespace(
            open=lambda p: types.SimpleNamespace(messages=[{"role": "user",
                                                             "content": "hi"}])))
    monkeypatch.setattr(lqc, "_agent", lambda: fake_agent)
    monkeypatch.setattr(lqc, "_trim_transcript", lambda session, budget: 0)
    client = lqc.LocalLMClient()
    monkeypatch.setattr(client, "publish_shared_chat", lambda: None)

    assert client.has_resumed_session() is False
    client.resume_session(target)
    assert client.has_resumed_session() is True
    client.unpin_resumed()
    assert client.has_resumed_session() is False
