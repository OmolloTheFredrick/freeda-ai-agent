"""``order()`` keeps a provider's key pool as a block.

Adding TokenHarbor behind OpenRouter must not let TokenHarbor's lower-usage
keys preempt the primary: an OpenRouter ``free_used/50`` and a TokenHarbor
7-day plan percentage are not the same scale. The healthiest key still leads
*within* each provider/model entry.
"""
from __future__ import annotations

from freeda_app.runtime import brains
from freeda_app.runtime.brains import Candidate


def _c(provider: str, model: str, key: str) -> Candidate:
    return Candidate(brain="base", provider=provider, model=model,
                     base_url="", api_key=key)


def _snap(cands, available=True):
    return {c.id: {"available": available, "cooldown_s": 0.0} for c in cands}


def test_rank_blocks_keeps_provider_order(monkeypatch):
    ranks = {
        ("openrouter", "a"): (0, 40.0),
        ("openrouter", "b"): (0, 10.0),
        ("tokenharbor", "c"): (0, 1.0),
        ("tokenharbor", "d"): (0, 0.5),
    }
    monkeypatch.setattr(brains, "_usage_rank",
                        lambda c: ranks[(c.provider, c.api_key)])
    cands = [_c("openrouter", "ling:free", "a"),
             _c("openrouter", "ling:free", "b"),
             _c("tokenharbor", "deepseek:free", "c"),
             _c("tokenharbor", "deepseek:free", "d")]
    out = brains._rank_blocks(cands)
    # OpenRouter leads (its best key b first); TokenHarbor follows, best first.
    assert [c.api_key for c in out] == ["b", "a", "d", "c"]


def test_a_lower_usage_fallback_still_waits(monkeypatch):
    ranks = {
        ("openrouter", "p"): (0, 4.0),
        ("tokenharbor", "f"): (0, 0.0),
    }
    monkeypatch.setattr(brains, "_usage_rank",
                        lambda c: ranks[(c.provider, c.api_key)])
    out = brains._rank_blocks([_c("openrouter", "m", "p"),
                               _c("tokenharbor", "m2", "f")])
    assert [c.provider for c in out] == ["openrouter", "tokenharbor"]


def test_order_keeps_the_primary_provider_ahead(monkeypatch):
    primary = [_c("openrouter", "ling:free", "p1"),
               _c("openrouter", "ling:free", "p2")]
    fallback = [_c("tokenharbor", "deepseek:free", "f1")]
    all_c = primary + fallback
    monkeypatch.setattr(brains, "chain", lambda b: list(all_c))
    monkeypatch.setattr(brains, "health", lambda b: _snap(all_c))
    monkeypatch.setattr(brains, "_quota_ok", lambda c: True)
    ranks = {("openrouter", "p2"): (0, 50.0), ("openrouter", "p1"): (0, 5.0),
             ("tokenharbor", "f1"): (0, 0.0)}
    monkeypatch.setattr(brains, "_usage_rank",
                        lambda c: ranks[(c.provider, c.api_key)])

    out = brains.order("base")
    assert [c.provider for c in out] == ["openrouter", "openrouter", "tokenharbor"]
    assert out[0].api_key == "p1"      # best primary key first
    assert out[-1].api_key == "f1"     # fallback last despite the lowest usage


def test_a_cooling_primary_yields_to_the_fallback(monkeypatch):
    primary = [_c("openrouter", "ling:free", "p1")]
    fallback = [_c("tokenharbor", "deepseek:free", "f1")]
    all_c = primary + fallback
    monkeypatch.setattr(brains, "chain", lambda b: list(all_c))
    monkeypatch.setattr(
        brains, "health",
        lambda b: {all_c[0].id: {"available": False, "cooldown_s": 120.0},
                   all_c[1].id: {"available": True, "cooldown_s": 0.0}})
    monkeypatch.setattr(brains, "_quota_ok", lambda c: True)
    monkeypatch.setattr(brains, "_usage_rank", lambda c: (0, 0.0))

    out = brains.order("base")
    assert [c.provider for c in out] == ["tokenharbor"]
