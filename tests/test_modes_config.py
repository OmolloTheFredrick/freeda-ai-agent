"""The unified mode/model config: ``freeda.modes.json`` drives modes and models.

The committed file reproduces today's behaviour; a config that says nothing
keeps the built-in defaults; and a checkout without the file falls back to the
old ``freeda_tools.json`` keys. Every check points ``FREEDA_MODES_CONFIG`` at a
throwaway file, so the real config is never mutated.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.runtime import context


@pytest.fixture
def modes_config(tmp_path, monkeypatch):
    """Write a throwaway ``freeda.modes.json`` and reload it for one test."""
    def write(body: dict) -> None:
        path = tmp_path / "modes.json"
        path.write_text(json.dumps({"version": 1, **body}), encoding="utf-8")
        monkeypatch.setenv("FREEDA_MODES_CONFIG", str(path))
        context.reload_tool_config(force=True)

    yield write
    monkeypatch.delenv("FREEDA_MODES_CONFIG", raising=False)
    context.reload_tool_config(force=True)


def test_the_committed_modes_file_loads(monkeypatch):
    monkeypatch.delenv("FREEDA_MODES_CONFIG", raising=False)
    context.reload_tool_config(force=True)
    assert context.active_modes_config_path().name == "freeda.modes.json"
    assert context.MODE_TIERS["chat"] == "base"
    assert context.MODE_TIERS["code"] == "code"
    assert context.MODE_LABELS["plan"] == "Brain Mode"
    assert context.DEFAULT_MODE == "chat"
    assert "ambient" in context.HIDDEN_MODES
    assert "ambient" not in context.VISIBLE_MODES
    assert context.MODELS[:4] == ["base", "think", "terminal", "code"]


def test_a_config_overrides_labels_tiers_tools_and_hidden(modes_config):
    modes_config({
        "default_mode": "work",
        "hidden_modes": ["guest"],
        "labels": {"chat": "Friendly"},
        "tiers": {"plan": "deep"},
        "modes": {
            "chat": {"label": "Chatty", "tier": "fast", "tools": ["recall"]},
            "code": {"tools": "*"},
        },
    })
    assert context.MODE_LABELS["chat"] == "Chatty"       # per-mode label wins
    assert context.MODE_TIERS["chat"] == "fast" and context.MODE_TIERS["plan"] == "deep"
    assert context.MODE_TOOL_NAMES["chat"] == ["recall"]
    assert context.MODE_TOOL_NAMES["code"] is None        # '*' -> all tools
    assert context.DEFAULT_MODE == "work"
    assert "guest" in context.HIDDEN_MODES


def test_a_broken_file_keeps_the_last_good_config(modes_config, tmp_path, monkeypatch):
    modes_config({"labels": {"chat": "Good"}})
    assert context.MODE_LABELS["chat"] == "Good"
    broken = tmp_path / "broken.json"
    broken.write_text("{ not json", encoding="utf-8")
    monkeypatch.setenv("FREEDA_MODES_CONFIG", str(broken))
    context.reload_tool_config(force=True)
    assert context.MODE_LABELS["chat"] == "Good"          # unchanged, not wiped


def test_an_unknown_mode_and_default_are_ignored(modes_config):
    modes_config({"default_mode": "nope", "modes": {"nope2": {"tier": "base"}}})
    assert context.DEFAULT_MODE == "chat"
    assert "nope2" not in context.VALID_MODES


def test_falls_back_to_defaults_without_a_modes_file(monkeypatch):
    monkeypatch.setattr(context, "MODES_CONFIG_NAME", "freeda.modes.__absent__.json")
    monkeypatch.delenv("FREEDA_MODES_CONFIG", raising=False)
    context.reload_tool_config(force=True)
    assert context.MODE_LABELS["plan"] == "Brain Mode"
    assert context.MODE_TIERS["chat"] == "base"
    assert "ambient" in context.HIDDEN_MODES
    assert context.MODE_TOOL_NAMES["chat"]                 # a default tool list


def test_the_phone_and_desktop_share_the_mode_source():
    from freeda_app.bridges import mobile_bridge

    context.reload_tool_config(force=True)
    expected = tuple(m for m in ("chat", "plan", "work", "research", "review",
                                 "voice", "guest", "code") if m in context.VISIBLE_MODES)
    assert mobile_bridge.phone_modes() == expected
    info = mobile_bridge.modes_info()
    assert [m["id"] for m in info["modes"]] == list(mobile_bridge.phone_modes())
    assert all(m["label"] == context.label_for_mode(m["id"]) for m in info["modes"])
    assert "terminal" not in [m["id"] for m in info["modes"]]
    assert info["models"] == list(context.MODELS)
