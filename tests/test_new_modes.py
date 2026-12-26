"""P5 modes: research, review, ambient, voice and guest.

The defaults are inert: existing modes keep their tools, tiers and notes. The
new modes take effect only when something selects them, and the two read-only
ones stay read-only even if the bridge adds ``chat`` to the active set (which it
always does) or a config adds a write tool back.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.runtime import context
from freeda_core import access, policy


@pytest.fixture
def tools_config(tmp_path, monkeypatch):
    """Write a throwaway ``freeda.modes.json`` and reload it for one test."""
    def write(body: dict) -> None:
        path = tmp_path / "modes.json"
        path.write_text(json.dumps({"version": 1, **body}), encoding="utf-8")
        monkeypatch.setenv("FREEDA_MODES_CONFIG", str(path))
        context.reload_tool_config(force=True)

    yield write
    monkeypatch.delenv("FREEDA_MODES_CONFIG", raising=False)
    context.reload_tool_config(force=True)


NEW_MODES = ("research", "review", "ambient", "voice", "guest")


def test_new_modes_are_registered(tools_config):
    tools_config({})
    for mode in NEW_MODES:
        assert mode in context.VALID_MODES
        assert context.label_for_mode(mode)
    # ambient is valid but hidden from user-facing switchers
    assert "ambient" not in context.VISIBLE_MODES
    assert set(NEW_MODES) - {"ambient"} <= set(context.VISIBLE_MODES)


def test_default_tiers(tools_config):
    tools_config({})
    assert context.brain_for_modes({"research"}) == "main"
    assert context.brain_for_modes({"review"}) == "deep"
    assert context.brain_for_modes({"voice"}) == "fast"
    assert context.brain_for_modes({"ambient"}) == "utility"
    assert context.brain_for_modes({"guest"}) == "base"
    # the historical map is untouched
    assert context.brain_for_modes({"chat"}) == "base"
    assert context.brain_for_modes({"plan"}) == "think"
    assert context.brain_for_modes({"code"}) == "code"


def test_guest_and_ambient_have_no_tools(tools_config):
    tools_config({})
    assert context.combined_tools({"chat", "guest"}) == []
    assert context.combined_tools({"chat", "ambient"}) == []
    assert context.needs_tools({"guest"}) is False
    assert context.needs_tools({"ambient"}) is False


def test_read_only_modes_are_exclusive(tools_config):
    tools_config({})
    for mode in ("research", "review"):
        allowed = context.combined_tools({"chat", mode})
        assert allowed is not None
        # No side-effect tool survives, even though chat was also "active".
        assert [t for t in allowed if policy.is_side_effect(t)] == []
    research = context.combined_tools({"chat", "research"})
    assert "exa_search" in research
    assert "read" in research
    review = context.combined_tools({"chat", "review"})
    assert "read" in review
    assert "exec" not in review and "write" not in review


def test_notifications_is_available_in_the_acting_modes(tools_config):
    """The notifications tool is in the acting modes, and never in read-only."""
    tools_config({})
    for mode in ("chat", "plan", "work"):
        allowed = context.combined_tools({mode})
        assert allowed is None or "notifications" in allowed, mode
    # It writes, so it is a side-effect tool and never survives a read-only turn.
    assert policy.is_side_effect("notifications")
    assert "notifications" not in (context.combined_tools({"chat", "research"}) or [])
    assert "notifications" not in (context.combined_tools({"chat", "review"}) or [])


def test_precedence_keeps_existing_order(tools_config):
    tools_config({})
    assert context.winning_mode({"chat"}) == "chat"
    assert context.winning_mode({"plan", "work"}) == "work"
    assert context.winning_mode({"terminal", "code"}) == "code"
    assert context.winning_mode({"chat", "research"}) == "research"
    assert context.winning_mode({"chat", "guest"}) == "guest"


def test_client_dominant_mode_uses_the_same_precedence(tools_config):
    tools_config({})
    from freeda_app.runtime import local_qwen_client as lqc

    for mode in NEW_MODES:
        assert lqc.LocalLMClient._dominant_mode({"chat", mode}) == mode
    assert lqc.LocalLMClient._dominant_mode({"plan", "work"}) == "work"
    assert lqc.LocalLMClient._dominant_mode({"terminal", "code"}) == "code"


@pytest.mark.parametrize("tool,mode", [
    ("exec", "research"), ("write", "review"), ("media", "research"),
    ("email", "review"), ("jira_create", "research"),
    ("status_set", "review"), ("remember", "research"),
])
def test_side_effect_tools_are_denied_in_read_only_modes(tool, mode):
    denied = policy.decide(tool, mode=mode, principal=access.OWNER_LOCAL)
    assert denied.allowed is False
    assert denied.gate == "mode"
    for ok in ("read", "exa_search", "session_read", "recall"):
        assert policy.decide(ok, mode=mode, principal=access.OWNER_LOCAL).allowed


def test_side_effect_gate_does_not_touch_chat():
    # Compatibility mode: the owner may still use every tool in chat.
    assert policy.decide("exec", mode="chat",
                         principal=access.OWNER_LOCAL).allowed


def test_guest_loads_no_memory(tools_config):
    tools_config({})
    assert context.memory_allowed({"guest"}) is False
    assert context.memory_allowed({"chat", "guest"}) is False
    assert context.memory_allowed({"ambient"}) is False
    assert context.memory_allowed({"chat"}) is True
    assert context.memory_allowed({"research"}) is True


def test_voice_has_a_short_reply_note(tools_config):
    tools_config({})
    note = context.mode_note({"voice"}).lower()
    assert "short" in note
    assert context.mode_note({"chat"}) == ""
    assert context.mode_note({"plan"}) == ""


def test_agent_select_tools_registers_new_modes(tools_config):
    # The second seam: the per-mode filter must know the new names, or it
    # silently falls back to chat's allowlist.
    tools_config({})
    from freeda_app.cli import agent

    research, _ = agent.select_tools({}, {}, mode="research")
    names = {t.name for t in research}
    assert "exa_search" in names
    assert "exec" not in names and "write" not in names

    guest, _ = agent.select_tools({}, {}, mode="guest")
    assert guest == []


def test_phone_modes_cover_the_new_modes(tools_config):
    tools_config({})
    from freeda_app.bridges import mobile_bridge as mb

    modes = mb.phone_modes()
    assert len(set(modes)) == len(modes)
    assert set(modes) <= set(context.VALID_MODES)
    for mode in ("research", "review", "voice", "guest"):
        assert mode in modes
    # ambient stays hidden; the terminal is its own surface.
    assert "ambient" not in modes
    assert "terminal" not in modes
    info = mb.modes_info()
    assert [m["id"] for m in info["modes"]] == list(modes)
    assert all(m["label"] for m in info["modes"])