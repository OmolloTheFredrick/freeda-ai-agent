"""Per-turn router: escalation on a failure run, optional trivial downgrade.

By default the router is inert — it returns the mode's own tier — so routing is
unchanged until a config opts in. Each check flips the config in a throwaway
file, so the real ``~/.freeda`` is never consulted.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.runtime import context
from freeda_app.runtime import router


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


def test_defaults_are_inert(tools_config):
    tools_config({})
    for modes, want in (({"chat"}, "base"), ({"plan"}, "think"),
                        ({"terminal"}, "terminal"), ({"code"}, "code")):
        for text, fails in (("hi", 0), ("", 0), ("please refactor this module", 0),
                            ("hi", 5), ("write code now", 9)):
            assert router.choose_tier(modes, text=text, prior_failures=fails) == want


def test_escalation(tools_config):
    tools_config({"tiers": {"chat": {"tier": "fast", "escalate_to": "deep"}},
                  "router": {"escalate_after": 2}})
    assert router.choose_tier({"chat"}, text="hello", prior_failures=0) == "fast"
    assert router.choose_tier({"chat"}, text="hello", prior_failures=1) == "fast"
    assert router.choose_tier({"chat"}, text="hello", prior_failures=2) == "deep"
    assert router.choose_tier({"chat"}, text="hello", prior_failures=7) == "deep"
    assert router.choose_tier({"plan"}, text="hello", prior_failures=9) == "think"


def test_escalate_after_knob(tools_config):
    tools_config({"tiers": {"chat": {"tier": "fast", "escalate_to": "deep"}},
                  "router": {"escalate_after": 1}})
    assert router.choose_tier({"chat"}, text="hi", prior_failures=1) == "deep"
    assert router.choose_tier({"chat"}, text="hi", prior_failures=0) == "fast"


def test_trivial_downgrade(tools_config):
    tools_config({"tiers": {"plan": "think"}, "router": {"downgrade_trivial": True}})
    assert router.choose_tier({"plan"}, text="hi there") == "fast"
    assert router.choose_tier({"plan"}, text="thanks!") == "fast"
    assert router.choose_tier({"plan"}, text="what is the plan?") == "think"
    assert router.choose_tier({"plan"}, text="refactor this") == "think"
    assert router.choose_tier({"plan"}, text="hi " + "x" * 60) == "think"


def test_downgrade_off_by_default(tools_config):
    tools_config({"tiers": {"plan": "think"}})
    assert router.choose_tier({"plan"}, text="hi") == "think"


def test_trivial_predicate():
    assert router._is_trivial("hey")
    assert not router._is_trivial("   ")
    assert not router._is_trivial("why?")
    assert not router._is_trivial("```py")
    assert not router._is_trivial("x" * 60)
    assert not router._is_trivial("one two three four five six seven")
