"""A code turn keeps the conversation it started in.

A code turn that times out is retried in place (``chat``/``achat``), and each
retry re-enters the runner. The runner used to re-read the *current* Freeda
conversation, so if another surface adopted a session and minted a new
conversation while the turn was in flight, the reply was logged into that new
conversation -- the live journal and the canonical log disagreed and one turn's
history split across two conversations. The conversation is now pinned at turn
start and only re-resolved by the next turn.
"""
from __future__ import annotations

import types

from freeda_app.runtime import code_backend
from freeda_app.runtime import local_qwen_client as lqc


def _plan(name: str = "code"):
    return types.SimpleNamespace(name=name)


def test_code_conversation_is_pinned_for_the_turn(monkeypatch, freeda_home):
    client = lqc.LocalLMClient()
    current = {"conv": "c-AAA"}
    monkeypatch.setattr(code_backend, "conversation", lambda: current["conv"])

    client._begin_code_turn(_plan())
    assert client._code_conversation() == "c-AAA"

    # Another surface adopts a session and mints a new conversation mid-turn.
    current["conv"] = "c-BBB"
    assert client._code_conversation() == "c-AAA"  # the reply stays put

    # Only a new turn re-resolves it.
    client._begin_code_turn(_plan())
    assert client._code_conversation() == "c-BBB"


def test_non_code_turn_does_not_pin(monkeypatch, freeda_home):
    client = lqc.LocalLMClient()
    monkeypatch.setattr(code_backend, "conversation", lambda: "c-AAA")
    client._begin_code_turn(_plan("chat"))
    assert client._code_turn_conv == ""
    assert client._code_conversation() == "c-AAA"


def test_resumed_chat_pin_is_captured(monkeypatch, freeda_home):
    client = lqc.LocalLMClient()
    monkeypatch.setattr(code_backend, "conversation", lambda: "c-AAA")
    client._resumed = object()
    client._begin_code_turn(_plan())
    assert client._code_conversation() == f"resume:{client._resumed}"
