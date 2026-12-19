"""Background chores pin themselves to the ``utility`` tier.

Session summaries, news summaries and song lookups are background work: they
must never spend the tier the user chose for chat (today ``base``/OpenRouter
nemotron). The client carries an explicit ``tier`` override through every
re-resolution of a turn, and each background call site names ``utility``.
"""
from __future__ import annotations

import asyncio

import pytest

from freeda_app.runtime import brains
from freeda_app.runtime import local_qwen_client as lqc
from freeda_app.runtime.brains import Candidate


def _cand(provider: str, model: str) -> Candidate:
    return Candidate(brain="utility", provider=provider, model=model,
                     base_url="", api_key="k")


def test_resolve_honours_explicit_tier(monkeypatch):
    client = object.__new__(lqc.LocalLMClient)
    monkeypatch.setattr(client, "_route_brain", lambda modes, text="": "base")
    assert client._resolve({"chat"}).brain == "base"
    assert client._resolve({"chat"}, tier="utility").brain == "utility"


def test_resolve_keeps_code_on_code(monkeypatch):
    client = object.__new__(lqc.LocalLMClient)
    monkeypatch.setattr(client, "_route_brain", lambda modes, text="": "base")
    assert client._resolve({"code"}, tier="utility").brain == "code"


def test_chat_no_think_forwards_tier(monkeypatch):
    client = object.__new__(lqc.LocalLMClient)
    seen: dict = {}

    def fake_chat(messages, **kwargs):
        seen.update(kwargs)
        return {"choices": []}

    monkeypatch.setattr(client, "chat", fake_chat)
    client.chat_no_think([{"role": "user", "content": "hi"}], tier="utility")
    assert seen["tier"] == "utility"
    assert seen["ephemeral"] is True
    assert seen["use_tools"] is False
    assert seen["modes"] == {"chat"}


def test_run_chat_threads_tier_to_every_resolution(monkeypatch):
    # Both the outer resolve and the per-attempt re-resolve must see the
    # override, or a mid-turn fallback would slip back to the chat tier.
    client = object.__new__(lqc.LocalLMClient)
    client._timeout_resume = None
    seen: dict = {}

    def fake_resolve(modes, use_tools=None, text="", tier=None):
        seen["resolve_tier"] = tier
        return lqc.Route("modes", "pyclaw", False, "active", "chat",
                         brain=tier or "base")

    async def fake_once(messages, max_tokens, modes, on_event, **kwargs):
        seen["once_tier"] = kwargs.get("tier")
        return {"ok": True}

    monkeypatch.setattr(client, "_resolve", fake_resolve)
    monkeypatch.setattr(client, "_run_chat_once", fake_once)
    monkeypatch.setattr(lqc, "_load_brains", lambda: None)

    out = asyncio.run(client._run_chat(
        [{"role": "user", "content": "hi"}], None, {"chat"}, None, tier="utility"))
    assert out == {"ok": True}
    assert seen == {"resolve_tier": "utility", "once_tier": "utility"}


def test_session_summary_requests_utility(monkeypatch, tmp_path):
    from freeda_app.tools import session_tools

    monkeypatch.setattr(
        session_tools, "_load_transcript",
        lambda sid: [{"role": "user", "content": f"turn {i}"} for i in range(4)])
    monkeypatch.setattr(session_tools, "SESSIONS_DIR", tmp_path)
    index = tmp_path / "index.md"
    index.write_text("# Freeda Session Index\n\n_No sessions summarised yet._\n")
    monkeypatch.setattr(session_tools, "INDEX_FILE", index)
    seen: dict = {}

    class FakeClient:
        def chat_no_think(self, messages, max_tokens=200, tier=None):
            seen["tier"] = tier
            return {"choices": [{"message": {"content": "## Summary\nfine"}}]}

    monkeypatch.setattr(lqc, "LocalLMClient", FakeClient)
    result = asyncio.run(
        session_tools.SessionSummariseTool().execute("c1", {"session_id": "s1"}))
    assert not result.is_error
    assert seen["tier"] == "utility"
    assert (tmp_path / "s1.md").exists()


def test_news_summary_requests_utility(monkeypatch):
    from freeda_app.surfaces import news_widget

    seen: dict = {}

    class FakeClient:
        def chat_no_think(self, messages, tier=None):
            seen["tier"] = tier
            return {"choices": [{"message": {"content": "Two quiet sentences."}}]}

    monkeypatch.setattr(news_widget, "client", FakeClient())
    monkeypatch.setattr(news_widget, "CACHE", {})
    monkeypatch.setattr(news_widget.cache, "save", lambda *a, **k: None)
    text = news_widget.summarize("A title", "an excerpt",
                                 "https://example.test/unique-story")
    assert seen["tier"] == "utility"
    assert text == "Two quiet sentences."


def test_song_info_uses_utility_chain(monkeypatch):
    from freeda_app.integrations import song_info

    monkeypatch.delenv("FREEDA_SONGINFO_MODELS", raising=False)
    monkeypatch.setattr(brains, "chain", lambda brain: [
        _cand("openrouter", "m1"),
        _cand("mlx", "local-model"),        # not a provider song_info speaks
        _cand("tokenharbor", "m2"),
    ])
    assert song_info._chain() == [("openrouter", "m1"), ("tokenharbor", "m2")]


def test_song_info_env_override_wins(monkeypatch):
    from freeda_app.integrations import song_info

    monkeypatch.setenv("FREEDA_SONGINFO_MODELS", "openrouter:x,tokenharbor:y")
    monkeypatch.setattr(brains, "chain", lambda brain: [_cand("openrouter", "z")])
    assert song_info._chain() == [("openrouter", "x"), ("tokenharbor", "y")]


def test_song_info_falls_back_without_a_tier(monkeypatch):
    from freeda_app.integrations import song_info

    monkeypatch.delenv("FREEDA_SONGINFO_MODELS", raising=False)

    def boom(brain):
        raise RuntimeError("no tiers")

    monkeypatch.setattr(brains, "chain", boom)
    assert song_info._chain() == song_info.DEFAULT_CHAIN