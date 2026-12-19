"""Model tiers: core brains plus inheriting tiers, and the mode -> tier map.

A tier (``main``/``deep``/``fast``/``utility``/``vision``) is a policy slot: it
reads a core brain's chain until it is given its own block, and nothing selects
a tier until a mode's config names one — so the defaults keep the historical
routing. Every test that reads config points ``FREEDA_MODES_CONFIG`` at a
throwaway file, so the real ``~/.freeda`` is never consulted.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.runtime import brains
from freeda_app.runtime import context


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


def test_names():
    assert brains.CORE_BRAINS == ("base", "think", "terminal", "code")
    assert brains.TIER_NAMES == ("main", "deep", "fast", "utility", "vision")
    assert brains.BRAIN_NAMES == brains.CORE_BRAINS + brains.TIER_NAMES
    assert all(t in brains._INHERITS for t in brains.TIER_NAMES)
    assert not any(b in brains._INHERITS for b in ("base", "code"))


def test_inheritance(monkeypatch):
    block = {
        "think": {"chain": [{"provider": "tokenharbor", "model": "gpt-6-luna",
                             "apiKey": "k1"}]},
        "base": {"chain": [{"provider": "mlx", "model": "qwen/qwen3.5-9b",
                            "apiKey": "k0"}]},
    }
    monkeypatch.setattr(brains, "load_brains", lambda: block)
    monkeypatch.setattr(brains, "_providers", lambda: {})
    assert brains.inherited_from("main") == "think"
    assert brains.inherited_from("fast") == "base"
    assert brains.inherited_from("code") is None
    assert [c.model for c in brains.chain("main")] == ["gpt-6-luna"]
    # A tier with its own block stops inheriting.
    block["deep"] = {"chain": [{"provider": "tokenharbor",
                                "model": "gpt-5.6-sol", "apiKey": "k2"}]}
    assert brains.inherited_from("deep") is None
    assert [c.model for c in brains.chain("deep")] == ["gpt-5.6-sol"]


def test_chain_skips_provider_entry_without_a_model(monkeypatch):
    """Malformed chain heads must not become invalid OpenCode refs like check/."""
    block = {"code": {"chain": [
        {"provider": "check"},
        {"provider": "tokenharbor", "model": "deepseek-v4.1-flash:free",
         "apiKey": "test-key"},
    ]}}
    monkeypatch.setattr(brains, "load_brains", lambda: block)
    monkeypatch.setattr(brains, "_providers", lambda: {
        "check": {"baseUrl": ""},
        "tokenharbor": {"baseUrl": "https://example.invalid/v1"},
    })

    candidates = brains.chain("code")

    assert [(candidate.provider, candidate.model) for candidate in candidates] == [
        ("tokenharbor", "deepseek-v4.1-flash:free")]


def test_default_mode_map_is_unchanged(tools_config):
    tools_config({})
    cases = [({"code"}, "code"), ({"terminal"}, "terminal"), ({"work"}, "think"),
             ({"plan"}, "think"), ({"chat"}, "base"), (set(), "base"),
             ({"plan", "work"}, "think"), ({"terminal", "code"}, "code")]
    for modes, want in cases:
        assert context.brain_for_modes(modes) == want, sorted(modes)


def test_normalize_tiers():
    tiers, escalate, warns = context._normalize_tiers(
        {"chat": "fast", "plan": {"tier": "main", "escalate_to": "deep"}})
    assert tiers["chat"] == "fast"
    assert tiers["plan"] == "main"
    assert not warns
    assert escalate["plan"] == "deep"
    assert "chat" not in escalate
    tiers2, escalate2, warns2 = context._normalize_tiers({"nope": "fast", "work": ""})
    assert any("nope" in w for w in warns2)
    assert tiers2["work"] == "think"
    assert escalate2 == {}


def test_normalize_router():
    router, warns = context._normalize_router({"escalate_after": 3,
                                               "downgrade_trivial": True})
    assert router["escalate_after"] == 3
    assert router["downgrade_trivial"] is True
    assert not warns
    router2, warns2 = context._normalize_router({"escalate_after": "x", "extra": 1})
    assert router2["escalate_after"] == 2
    assert any("escalate_after" in w for w in warns2)
    assert any("extra" in w for w in warns2)
    assert context.DEFAULT_ROUTER == {"escalate_after": 2, "downgrade_trivial": False}


def test_winning_mode(tools_config):
    tools_config({})
    assert context.winning_mode({"plan", "code"}) == "code"
    assert context.winning_mode({"terminal", "plan"}) == "terminal"
    assert context.winning_mode(set()) == "chat"
    assert context.mode_policy({"plan"})[0] == context.brain_for_modes({"plan"})


def test_config_override_changes_routing(tools_config):
    tools_config({"tiers": {"chat": "fast"}})
    assert context.brain_for_modes({"chat"}) == "fast"
    assert context.brain_for_modes({"plan"}) == "think"
