"""A mode change with a project session open is confirmed before it applies.

The card is what stops a turn from being recorded in an open project session
from another mode without the owner noticing (the poisoning this fix follows).
Everything runs against a throwaway ``FREEDA_HOME`` and stubbed assistant.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def assistant_stub(monkeypatch):
    import assistant

    monkeypatch.setattr(assistant, "get_modes",
                        lambda: {"code": False, "work": True, "brain": False})
    monkeypatch.setattr(assistant, "set_modes", lambda *args: None)
    return assistant


@pytest.fixture
def api(freeda_home, assistant_stub, monkeypatch):
    import workspace

    monkeypatch.setattr(workspace, "_warm_usage", lambda: None)
    return workspace.WorkspaceApi()


def test_no_open_session_switches_without_a_card(api, monkeypatch):
    import approvals

    asked = []
    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(approvals, "request_approval",
                        lambda **kw: asked.append(kw) or True)

    assert api.set_mode("code") == {"ok": True, "mode": "code"}
    assert asked == []


def test_open_session_deny_keeps_the_previous_mode(api, monkeypatch):
    import approvals
    import code_backend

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
    assert "wire the mobile gateway" in cards[0]["meta"][1]["value"]


def test_open_session_approve_switches(api, monkeypatch):
    import approvals

    monkeypatch.setattr(approvals, "has_sink", lambda: True)
    monkeypatch.setattr(approvals, "request_approval", lambda **kw: True)

    api._open_conv = "c-1-abc"
    api._set_mode("code")

    assert api.set_mode("chat") == {"ok": True, "mode": "chat"}
    assert api._mode == "chat"


def test_a_missing_card_sink_does_not_wedge_the_switch(api, monkeypatch):
    import approvals

    monkeypatch.setattr(approvals, "has_sink", lambda: False)

    def _boom(**kw):  # pragma: no cover - must not be reached
        raise AssertionError("no card should be requested without a sink")

    monkeypatch.setattr(approvals, "request_approval", _boom)
    api._open_conv = "c-1-abc"
    api._set_mode("code")

    assert api.set_mode("chat") == {"ok": True, "mode": "chat"}
