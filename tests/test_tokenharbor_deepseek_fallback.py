"""TokenHarbor DeepSeek returns to any free key below the switch threshold."""
from __future__ import annotations

import json
import time
import asyncio
from types import SimpleNamespace

from freeda_app.runtime import brains
from freeda_app.runtime import local_qwen_client as lqc


FREE_MODEL = "deepseek-v4.1-flash:free"
PAID_MODEL = "deepseek-v4.1-flash-1017"
SELECTED_KEY = "selected-test-key"
OTHER_KEY = "other-test-key"


def _providers(marked=True):
    selected_meta = {"apiKey": SELECTED_KEY, "email": "private@example.test"}
    if marked:
        selected_meta[brains.TOKENHARBOR_DEEPSEEK_FALLBACK_MARKER] = True
    return {
        "tokenharbor": {
            "baseUrl": "https://tokenharbor.example/v1",
            "apiKey": OTHER_KEY,
            "apiKeys": [OTHER_KEY, SELECTED_KEY],
            "keysgeneral": [selected_meta],
        },
        "openrouter": {
            "baseUrl": "https://openrouter.example/v1",
            "apiKey": "openrouter-test-key",
            "apiKeys": ["openrouter-test-key"],
        },
    }


def _configure(monkeypatch, tmp_path, *, usage=None, marked=True):
    config = _providers(marked)
    monkeypatch.setattr(brains, "_providers", lambda: config)
    monkeypatch.setattr(brains, "_file_brains", lambda: {
        "think": {"chain": [
            {"provider": "tokenharbor", "model": FREE_MODEL},
            {"provider": "tokenharbor", "model": "mimo-v2.6-flash:free"},
            {"provider": "openrouter", "model": "openrouter/free"},
        ]}
    })
    monkeypatch.setattr(brains, "_usage_cache_path",
                        lambda: tmp_path / "usage.json")
    monkeypatch.setattr(brains, "_state_path",
                        lambda: tmp_path / "state.json")
    def read_usage(provider, key, *, allow_reset=False):
        path = tmp_path / "usage.json"
        if path.is_file():
            cache = json.loads(path.read_text())
            cached = cache.get(brains._usage_ident(provider, key))
            if isinstance(cached, dict):
                return cached
        if isinstance(usage, dict) and "used_pct" not in usage:
            return usage.get(key)
        return usage

    monkeypatch.setattr(brains, "_usage_reading", read_usage)


def _reading(pct, *, reset_delta=3600):
    return {"used_pct": pct, "resets": time.time() + reset_delta}


def test_any_open_key_uses_free_model_without_key_cycling(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, usage={
        OTHER_KEY: _reading(98.9), SELECTED_KEY: _reading(100),
    })

    candidates = brains.chain("think")
    tokenharbor = [c for c in candidates if c.provider == "tokenharbor"]

    assert [c.model for c in tokenharbor] == [FREE_MODEL, "mimo-v2.6-flash:free"]
    assert all(c.api_key == OTHER_KEY for c in tokenharbor)
    assert all("private@example.test" not in c.label for c in tokenharbor)


def test_at_99_switches_deepseek_candidate_to_paid_route(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, usage={
        OTHER_KEY: _reading(99), SELECTED_KEY: _reading(100),
    })

    candidates = brains.chain("think")
    tokenharbor = [c for c in candidates if c.provider == "tokenharbor"]

    assert tokenharbor[0].model == PAID_MODEL
    assert tokenharbor[0].api_key == SELECTED_KEY
    assert all(c.api_key == SELECTED_KEY for c in tokenharbor)


def test_reopened_key_returns_route_to_free_model(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, usage={
        OTHER_KEY: _reading(100), SELECTED_KEY: _reading(100),
    })
    assert brains.chain("think")[0].model == PAID_MODEL

    _configure(monkeypatch, tmp_path, usage={
        OTHER_KEY: _reading(10), SELECTED_KEY: _reading(100),
    })
    candidate = brains.chain("think")[0]
    assert candidate.model == FREE_MODEL
    assert candidate.api_key == OTHER_KEY


def test_unmarked_pool_preserves_existing_key_expansion(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, marked=False)

    candidates = brains.chain("think")
    tokenharbor_free = [c for c in candidates
                        if c.provider == "tokenharbor" and c.model == FREE_MODEL]

    assert [c.api_key for c in tokenharbor_free] == [OTHER_KEY, SELECTED_KEY]


def test_paid_candidate_is_not_blocked_by_free_allowance(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, usage={"used_pct": 100.0, "resets": time.time() + 3600})
    paid = brains.Candidate("think", "tokenharbor", PAID_MODEL,
                            "https://tokenharbor.example/v1", SELECTED_KEY)
    monkeypatch.setattr(brains, "_keysgeneral_meta", lambda provider: {
        SELECTED_KEY: {"status": "quota_exhausted", "gate": "free_daily",
                       "quotaUntil": "2999-01-01T00:00:00+00:00"}
    })

    assert not brains.quota_blocked(paid)


def test_free_quota_error_marks_usage_and_selects_paid_candidate(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, usage={
        OTHER_KEY: _reading(98), SELECTED_KEY: _reading(99),
    })
    free = brains.chain("think")[0]
    error = "HTTP 429: weekly free allowance exhausted"

    assert brains.tokenharbor_deepseek_free_quota_error(free, error)
    brains.report_failure("think", free, "rate_limit", error)

    switched = brains.chain("think")[0]
    cache = json.loads((tmp_path / "usage.json").read_text())
    state = json.loads((tmp_path / "state.json").read_text())
    assert switched.model == PAID_MODEL
    assert cache[brains._usage_ident("tokenharbor", free.api_key)]["used_pct"] == 100.0
    assert OTHER_KEY not in json.dumps(cache)
    assert OTHER_KEY not in json.dumps(state)
    assert "weekly free allowance exhausted" not in json.dumps(state)


def test_non_quota_errors_do_not_mark_free_allowance(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path, usage=None)
    free = brains.chain("think")[0]

    assert not brains.tokenharbor_deepseek_free_quota_error(
        free, "HTTP 503: upstream server unavailable")
    brains.report_failure("think", free, "server_error", "HTTP 503: upstream server unavailable")

    assert brains.chain("think")[0].model == FREE_MODEL


def test_near_threshold_free_usage_is_refreshed_without_waiting_for_cache_ttl(
        monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path)
    candidate = brains.chain("think")[0]
    cache_path = tmp_path / "usage.json"
    cache_path.write_text(json.dumps({
        brains._usage_ident("tokenharbor", key): {
            "used_pct": 98.0, "at": time.time(),
            "resets": time.time() + 3600,
        }
        for key in (OTHER_KEY, SELECTED_KEY)
    }))
    calls = []

    class Reader:
        def fetch_all(self, candidates, refresh=False):
            calls.append((list(candidates), refresh))

    monkeypatch.setattr(brains, "_usage_probe_module", lambda: Reader())

    count = brains.refresh_usage([candidate])

    assert count == 2
    assert len(calls) == 1 and calls[0][1] is True
    assert len(calls[0][0]) == 2
    assert all(c.model == FREE_MODEL for c in calls[0][0])


def _run_client_with_candidates(monkeypatch, candidates, *, on_free_error=False,
                                switch_after_refresh=False):
    class FakeBrains:
        def __init__(self):
            self.switched = False
            self.failed_free = False

        def chain(self, brain):
            if self.switched:
                return [candidates[1]]
            return [candidates[0]]

        def refresh_usage(self, _candidates):
            if switch_after_refresh:
                self.switched = True

        def order(self, _brain, items):
            return list(items)

        def limit_reached(self, _cand):
            return False

        def classify_error(self, error):
            return "rate_limit" if "429" in str(error) else "unknown"

        def report_failure(self, _brain, cand, _category, _error):
            self.failed_free = cand.model == FREE_MODEL

        def tokenharbor_deepseek_free_quota_error(self, cand, error):
            return (cand.model == FREE_MODEL and
                    "free allowance exhausted" in str(error).lower())

        def next_available(self, _brain, exclude=()):
            if self.failed_free and candidates[1].id not in exclude:
                return candidates[1]
            return None

        def should_rotate(self, _category):
            return True

        def persist_active(self, *_args):
            return None

        def report_success(self, *_args):
            return None

    fake_brains = FakeBrains()
    client = object.__new__(lqc.LocalLMClient)
    client._timeout_resume = None
    client._forced_provider = None
    client._failover = {}
    client._log = lambda *_args, **_kwargs: None
    plan = lqc.Route("modes", "pyclaw", False, "active", "chat", brain="think")
    calls = []

    async def fake_once(*_args, **_kwargs):
        calls.append(client._forced_provider.model)
        if on_free_error and calls[-1] == FREE_MODEL:
            raise lqc.APIError("HTTP 429: weekly free allowance exhausted")
        return {"ok": True}

    monkeypatch.setattr(client, "_resolve", lambda *args, **kwargs: plan)
    monkeypatch.setattr(client, "_candidate_provider", lambda cand, _brain: SimpleNamespace(
        name=cand.provider, model=cand.model, base_url=cand.base_url,
        api_key=cand.api_key))
    monkeypatch.setattr(client, "_run_chat_once", fake_once)
    monkeypatch.setattr(lqc, "_load_brains", lambda: fake_brains)
    monkeypatch.setattr(lqc, "_load_cost", lambda: None)

    result = asyncio.run(client._run_chat(
        [{"role": "user", "content": "hello"}], None, {"chat"}, None))
    return result, calls


def test_same_turn_quota_rejection_switches_to_paid_candidate(monkeypatch):
    free = brains.Candidate("think", "tokenharbor", FREE_MODEL,
                            "https://tokenharbor.example/v1", SELECTED_KEY)
    paid = brains.Candidate("think", "tokenharbor", PAID_MODEL,
                            "https://tokenharbor.example/v1", SELECTED_KEY)

    result, calls = _run_client_with_candidates(
        monkeypatch, [free, paid], on_free_error=True)

    assert result == {"ok": True}
    assert calls == [FREE_MODEL, PAID_MODEL]


def test_refreshed_99_percent_route_starts_with_paid_candidate(monkeypatch):
    free = brains.Candidate("think", "tokenharbor", FREE_MODEL,
                            "https://tokenharbor.example/v1", SELECTED_KEY)
    paid = brains.Candidate("think", "tokenharbor", PAID_MODEL,
                            "https://tokenharbor.example/v1", SELECTED_KEY)

    result, calls = _run_client_with_candidates(
        monkeypatch, [free, paid], switch_after_refresh=True)

    assert result == {"ok": True}
    assert calls == [PAID_MODEL]
