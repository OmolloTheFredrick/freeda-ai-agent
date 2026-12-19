"""Per-turn cost cap: estimate a turn's spend and gate it on the budget.

The cap is opt-in: with no budget, or no price for any candidate on the tier's
chain, every turn is allowed. Each check writes a throwaway config and injects
its own ``ask``, so no test touches the real ``~/.freeda`` or approvals UI.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.runtime import context
from freeda_app.runtime import context_utils
from freeda_app.runtime import cost
from freeda_app.runtime import brains
from freeda_app.runtime.brains import Candidate


@pytest.fixture
def tools_config(tmp_path, monkeypatch):
    """Write a throwaway ``freeda.modes.json`` and reload it for one test."""
    def write(body: dict) -> None:
        path = tmp_path / "modes.json"
        path.write_text(json.dumps({"version": 1, **body}), encoding="utf-8")
        monkeypatch.setenv("FREEDA_MODES_CONFIG", str(path))
        monkeypatch.delenv("FREEDA_TURN_BUDGET", raising=False)
        context.reload_tool_config(force=True)

    yield write
    monkeypatch.delenv("FREEDA_MODES_CONFIG", raising=False)
    monkeypatch.delenv("FREEDA_TURN_BUDGET", raising=False)
    context.reload_tool_config(force=True)


def _cand(provider: str, model: str) -> Candidate:
    return Candidate(brain="think", provider=provider, model=model,
                     base_url="", api_key="k")


def _ask(approved: bool, box: list):
    def ask(**kwargs):
        box.append(kwargs)
        return approved
    return ask


MESSAGES = [{"role": "user", "content": "hello there, do a thing"}]


def test_no_budget_is_inert(tools_config):
    tools_config({"budget": {"usd": 0.0,
                             "prices": {"tokenharbor/gpt-6-luna": {"in": 5, "out": 15}}}})
    info = cost.check_turn("think", MESSAGES, 2000)
    assert info["allowed"] is True
    assert info["asked"] is False
    assert info.get("needs_approval") is not True


def test_no_price_is_inert(tools_config):
    tools_config({"budget": {"usd": 1.0, "prices": {}}})
    info = cost.check_turn("think", MESSAGES, 2000)
    assert info["allowed"] is True
    assert info["usd"] == 0.0


def test_under_budget_proceeds(tools_config, monkeypatch):
    monkeypatch.setattr(context_utils, "estimate_tokens",
                        lambda text, *a, **k: 10 if text else 0)
    tools_config({"budget": {"usd": 1.0,
                             "prices": {"tokenharbor/gpt-6-luna": {"in": 0.5, "out": 1.5}}}})
    monkeypatch.setattr(brains, "chain",
                        lambda brain: [_cand("tokenharbor", "gpt-6-luna")])
    # 10 prompt tokens, max_tokens=500 -> 10/1000*0.5 + 500/1000*1.5 = 0.755
    info = cost.check_turn("think", [{"role": "user", "content": "hi"}], 500)
    assert info["allowed"] is True
    assert info["usd"] == pytest.approx(0.755)
    assert info["asked"] is False


def test_estimate_math(monkeypatch):
    monkeypatch.setattr(context_utils, "estimate_tokens",
                        lambda text, *a, **k: 10 if text else 0)
    ctx_budget = context.BUDGET
    ctx_budget["prices"] = {"p/x": {"in": 0.5, "out": 1.5}}
    try:
        usd = cost.estimate_usd("p", "x", [{"role": "user", "content": "hi"}], 500)
        assert usd == pytest.approx(0.755)
        assert cost.estimate_usd("p", "unknown", [{"role": "user", "content": "hi"}], 500) == 0.0
    finally:
        ctx_budget["prices"] = {}


def test_price_lookup_precedence(tools_config):
    tools_config({"budget": {"prices": {
        "tokenharbor": {"in": 1, "out": 1},
        "gpt-6-luna": {"in": 2, "out": 2},
        "tokenharbor/gpt-6-luna": {"in": 3, "out": 3},
    }}})
    assert cost.price_for("tokenharbor", "gpt-6-luna") == (3.0, 3.0)
    assert cost.price_for("tokenharbor", "other") == (1.0, 1.0)
    assert cost.price_for("elsewhere", "gpt-6-luna") == (2.0, 2.0)
    assert cost.price_for("elsewhere", "nothing") == (0.0, 0.0)


def test_cheapest_candidate(monkeypatch, tools_config):
    tools_config({"budget": {"prices": {
        "cheap/one": {"in": 0.1, "out": 0.1},
        "dear/two": {"in": 9.0, "out": 9.0},
    }}})
    monkeypatch.setattr(brains, "chain",
                        lambda brain: [_cand("dear", "two"), _cand("cheap", "one")])
    assert cost.cheapest_candidate("think") == ("cheap", "one")
    # No priced candidate -> None (cap stays out of the way).
    monkeypatch.setattr(brains, "chain", lambda brain: [_cand("free", "thing")])
    assert cost.cheapest_candidate("think") is None


def test_over_budget_asks_and_approves(tools_config, monkeypatch):
    monkeypatch.setattr(context_utils, "estimate_tokens",
                        lambda text, *a, **k: 1000 if text else 0)
    tools_config({"budget": {"usd": 0.01,
                             "prices": {"p/x": {"in": 10, "out": 10}}}})
    monkeypatch.setattr(brains, "chain", lambda brain: [_cand("p", "x")])
    box: list = []
    info = cost.gate("think", [{"role": "user", "content": "hi"}], 500,
                     ask=_ask(True, box))
    assert len(box) == 1 and box[0]["kind"] == "budget"
    assert info["asked"] is True
    assert info["allowed"] is True
    assert info.get("needs_approval") is None


def test_over_budget_deny_cancels(tools_config, monkeypatch):
    monkeypatch.setattr(context_utils, "estimate_tokens",
                        lambda text, *a, **k: 1000 if text else 0)
    tools_config({"budget": {"usd": 0.01,
                             "prices": {"p/x": {"in": 10, "out": 10}}}})
    monkeypatch.setattr(brains, "chain", lambda brain: [_cand("p", "x")])
    info = cost.gate("think", [{"role": "user", "content": "hi"}], 500,
                     ask=_ask(False, []))
    assert info["asked"] is True
    assert info["allowed"] is False
    assert "over" in info["message"]


def test_env_override_budget(tools_config, monkeypatch):
    tools_config({"budget": {"usd": 0.0, "prices": {"p/x": {"in": 10, "out": 10}}}})
    monkeypatch.setattr(context_utils, "estimate_tokens",
                        lambda text, *a, **k: 1000 if text else 0)
    monkeypatch.setattr(brains, "chain", lambda brain: [_cand("p", "x")])
    assert cost.budget_usd() == 0.0
    monkeypatch.setenv("FREEDA_TURN_BUDGET", "0.01")
    assert cost.budget_usd() == pytest.approx(0.01)
    assert cost.check_turn("think", [{"role": "user", "content": "hi"}],
                           500)["needs_approval"] is True


def test_client_consults_the_cap_and_cancels(monkeypatch):
    # Wiring: an over-budget denial from the cap must stop the turn before it
    # spends anything. The chain is faked so no provider is contacted.
    import asyncio

    from freeda_app.runtime import local_qwen_client as lqc

    class FakeBrains:
        def chain(self, brain):
            return [_cand("p", "x")]

        def refresh_usage(self, candidates):
            return None

        def order(self, brain, candidates):
            return list(candidates)

        def quota_blocked(self, cand):
            return False

    class FakeCost:
        called = False

        def gate(self, brain, messages, max_tokens):
            FakeCost.called = True
            return {"allowed": False, "asked": True, "usd": 5.0, "budget": 0.01,
                    "provider": "p", "model": "x",
                    "message": "turn cancelled: over budget"}

    client = object.__new__(lqc.LocalLMClient)
    client._timeout_resume = None
    client._forced_provider = None
    client._failover = {}
    client._log = lambda *a, **k: None
    plan = lqc.Route("modes", "pyclaw", False, "active", "chat", brain="think")
    monkeypatch.setattr(client, "_resolve",
                        lambda modes, use_tools=None, text="", tier=None: plan)
    monkeypatch.setattr(lqc, "_load_brains", lambda: FakeBrains())
    monkeypatch.setattr(lqc, "_load_cost", lambda: FakeCost())

    with pytest.raises(lqc.APIError, match="over budget"):
        asyncio.run(client._run_chat([{"role": "user", "content": "hi"}], None,
                                     {"chat"}, None))
    assert FakeCost.called

