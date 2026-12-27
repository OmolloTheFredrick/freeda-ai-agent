"""Model registry and roles: windows, endpoints, capabilities, and resolution.

Every test that touches config points ``FREEDA_MODES_CONFIG`` at a throwaway
file, so the real ``~/.freeda`` is never consulted.
"""
from __future__ import annotations

import json
import sys
import types

import pytest

from freeda_app.runtime import brains
from freeda_app.runtime import context
from freeda_core import extract, models, snapshot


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


# --------------------------------------------------------------------------- catalog

def test_roles_are_declared_in_order():
    assert models.ROLES == ("main", "fast", "deep", "utility", "vision", "code")
    assert set(models.ROLES) <= set(brains.BRAIN_NAMES)
    assert set(models.ROLES) == set(models.ROLE_PURPOSE)


def test_lookup_and_window_prefer_the_registry():
    meta = models.lookup("tokenharbor", "deepseek-v4.1-flash:free")
    assert meta is not None and meta.key == "tokenharbor/deepseek-v4.1-flash:free"
    assert models.window("tokenharbor", "deepseek-v4.1-flash:free") == 1_048_576


def test_unknown_model_is_conservative():
    assert models.lookup("nope", "made-up") is None
    assert models.window("nope", "made-up") == models.DEFAULT_WINDOW
    assert models.endpoint("nope", "made-up") == models.CHAT
    # Unknown models are assumed callable with tools, but not with vision.
    assert models.supports("nope", "made-up", "tools") is True
    assert models.supports("nope", "made-up", "vision") is False


def test_luna_is_registered_but_gated_on_the_responses_adapter():
    assert models.endpoint("tokenharbor", "gpt-6-luna") == models.RESPONSES
    assert models.ENDPOINTS[models.RESPONSES] is False
    assert models.is_available(models.lookup("tokenharbor", "gpt-6-luna")) is False
    assert models.supports("tokenharbor", "gpt-6-luna", "vision") is True


# --------------------------------------------------------------------------- resolution

def _fake_chain(monkeypatch, mapping):
    monkeypatch.setattr(brains, "chain", lambda brain: mapping.get(brain, []))
    monkeypatch.setattr(brains, "inherited_from", lambda brain: None)


def _cand(provider, model):
    return brains.Candidate(brain="x", provider=provider, model=model,
                            base_url="", api_key="k")


def test_resolve_reports_the_declared_head_and_inheritance(monkeypatch):
    _fake_chain(monkeypatch, {"utility": [_cand("tokenharbor", "gpt-6-luna")]})
    monkeypatch.setattr(brains, "inherited_from", lambda brain: "base")
    got = models.resolve("utility")
    assert (got.provider, got.model) == ("tokenharbor", "gpt-6-luna")
    assert got.inherited is True
    assert got.usable is False            # responses adapter missing


def test_pick_skips_an_unusable_head_for_the_next_candidate(monkeypatch):
    _fake_chain(monkeypatch, {"utility": [
        _cand("tokenharbor", "gpt-6-luna"),               # responses, unavailable
        _cand("tokenharbor", "deepseek-v4.1-flash:free"),  # chat, available
    ]})
    # The declared head is Luna, but the usable pick is the chat model behind it.
    assert models.resolve("utility").model == "gpt-6-luna"
    picked = models.pick("utility")
    assert picked is not None and picked.model == "deepseek-v4.1-flash:free"
    assert models.role_model("utility") == ("tokenharbor", "deepseek-v4.1-flash:free")


def test_pick_honours_a_required_capability(monkeypatch):
    _fake_chain(monkeypatch, {"vision": [
        _cand("tokenharbor", "deepseek-v4.1-flash:free"),   # no vision
        _cand("openrouter", "nvidia/nemotron-3.5-super-vl:free"),  # vision
    ]})
    assert models.role_model("vision")[1] == "deepseek-v4.1-flash:free"
    assert models.role_model("vision", require=("vision",))[1] == \
        "nvidia/nemotron-3.5-super-vl:free"


def test_role_model_falls_back_to_the_head_when_nothing_is_usable(monkeypatch):
    _fake_chain(monkeypatch, {"utility": [_cand("tokenharbor", "gpt-6-luna")]})
    assert models.pick("utility") is None
    assert models.role_model("utility") == ("tokenharbor", "gpt-6-luna")


def test_empty_chain_falls_back_to_the_base_brain(monkeypatch):
    _fake_chain(monkeypatch, {"base": [_cand("mlx", "qwen3.5-9b-mlx-4bit")]})
    assert models.role_model("code") == ("mlx", "qwen3.5-9b-mlx-4bit")


def test_unknown_role_is_refused():
    with pytest.raises(ValueError):
        models.resolve("nope")


def test_describe_names_the_pick_and_the_declared_head(monkeypatch):
    _fake_chain(monkeypatch, {"utility": [
        _cand("tokenharbor", "gpt-6-luna"),
        _cand("tokenharbor", "deepseek-v4.1-flash:free"),
    ]})
    info = models.describe("utility")
    assert info["role"] == "utility"
    assert info["model"] == "gpt-6-luna"
    assert info["available"] is False
    assert info["usable"] is True
    assert info["picked"] == "tokenharbor/deepseek-v4.1-flash:free"
    assert info["purpose"] == models.ROLE_PURPOSE["utility"]
    assert set(models.all_roles()) == set(models.ROLES)


# --------------------------------------------------------------------------- consumers

def _fake_assistant(monkeypatch, calls):
    class Client:
        def summarize_segment(self, text, model=""):
            calls.append(model)
            return "Goal: " + text[:10]

    # Patch the real module attribute: ``from freeda_app.runtime import
    # assistant`` resolves the attribute on the already-imported package, so a
    # sys.modules insertion no longer intercepts it.
    import freeda_app.runtime.assistant as real_assistant
    monkeypatch.setattr(real_assistant, "Z", types.SimpleNamespace(c=Client()))


def test_utility_summariser_routes_to_the_utility_model(monkeypatch):
    calls: list[str] = []
    _fake_assistant(monkeypatch, calls)
    _fake_chain(monkeypatch, {"utility": [_cand("tokenharbor", "deepseek-v4.1-flash:free")]})
    summariser = models.utility_summariser()
    assert callable(summariser)
    summariser("hello world")
    assert calls == ["deepseek-v4.1-flash:free"]


def test_utility_summariser_is_none_without_a_client(monkeypatch):
    _fake_chain(monkeypatch, {"utility": [_cand("tokenharbor", "deepseek-v4.1-flash:free")]})
    import freeda_app.runtime.assistant as real_assistant
    monkeypatch.setattr(real_assistant, "Z", types.SimpleNamespace(c=None))
    assert models.utility_summariser() is None


def test_snapshot_default_summariser_uses_the_registry(monkeypatch):
    monkeypatch.setattr(models, "utility_summariser", lambda: "SENTINEL")
    assert snapshot.default_summariser() == "SENTINEL"


def test_extraction_binding_points_at_utility(monkeypatch):
    assert extract.EXTRACTION_ROLE == "utility"
    _fake_chain(monkeypatch, {"utility": [_cand("tokenharbor", "deepseek-v4.1-flash:free")]})
    assert extract.extraction_model() == ("tokenharbor", "deepseek-v4.1-flash:free")
