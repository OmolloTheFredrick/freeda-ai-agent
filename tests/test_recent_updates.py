"""The recent-updates digest: flag, registry, isolation, adapters, the tool."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from freeda_app.shared import recent_updates as ru
from freeda_app.tools import recent_updates_tool as rut


# ---------------------------------------------------------------------------
# Flag and registry
# ---------------------------------------------------------------------------
def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv(ru.ENV_FLAG, raising=False)
    assert ru.enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_flag_accepts_true_words(monkeypatch, value):
    monkeypatch.setenv(ru.ENV_FLAG, value)
    assert ru.enabled() is True


def test_flag_rejects_false_words(monkeypatch):
    monkeypatch.setenv(ru.ENV_FLAG, "0")
    assert ru.enabled() is False


def test_registry_order_is_stable():
    assert [s.name for s in ru.registered()] == ["news", "jira", "email", "work", "banking"]


# ---------------------------------------------------------------------------
# Fake source
# ---------------------------------------------------------------------------
class FakeSource(ru.Source):
    def __init__(self, name, items=None, error=None, available=True):
        self.name = name
        self._items = items or []
        self._error = error
        self._available = available

    def available(self):
        return self._available

    def fetch(self, spec):
        if self._error:
            raise RuntimeError(self._error)
        return ru.SourceResult(self.name, list(self._items))


# ---------------------------------------------------------------------------
# digest isolation
# ---------------------------------------------------------------------------
def test_digest_isolates_a_failing_source():
    good = FakeSource("news", [{"title": "Hello", "detail": "world", "when": ""}])
    bad = FakeSource("jira", error="boom")
    off = FakeSource("email", available=False)
    data = ru.digest(ru.QuerySpec(limit=5), sources=[good, bad, off])
    by = {r.source: r for r in data["sources"]}
    assert by["news"].ok and by["news"].items[0]["title"] == "Hello"
    assert by["jira"].error == "RuntimeError: boom"
    assert by["email"].error == "not configured"


def test_digest_only_filter_selects_one_source():
    a = FakeSource("news", [{"title": "a"}])
    b = FakeSource("jira", [{"title": "b"}])
    data = ru.digest(ru.QuerySpec(only=("jira",)), sources=[a, b])
    assert [r.source for r in data["sources"]] == ["jira"]


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def test_render_formats_headings_items_and_errors():
    src = FakeSource("news", [{"title": "T", "detail": "D", "when": "now"}])
    text = ru.render(ru.digest(ru.QuerySpec(), sources=[src]))
    assert text.startswith("News:")
    assert "• T — D (now)" in text


def test_render_marks_empty_and_error():
    data = {"sources": [ru.SourceResult("work", []),
                        ru.SourceResult("jira", [], error="nope")]}
    text = ru.render(data)
    assert "Recent work: nothing new" in text
    assert "Jira: unavailable (nope)" in text


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------
def test_news_source_summarizes_feed_items():
    def fetch_feed(url, limit):
        return [{"title": "AI story", "link": "http://x", "summary": "s"}]

    src = ru.NewsSource(fetch_feed=fetch_feed, summarize=lambda t, e, l: "one line",
                        feeds=[("TechCrunch", "http://feed")])
    res = src.fetch(ru.QuerySpec(limit=3, topics=("technology",)))
    assert res.ok
    assert res.items[0]["title"] == "AI story"
    assert res.items[0]["detail"] == "one line"


def test_news_source_isolates_a_bad_feed():
    def bad(url, limit):
        raise ValueError("nope")

    src = ru.NewsSource(fetch_feed=bad, summarize=lambda *a: "x", feeds=[("A", "u")])
    res = src.fetch(ru.QuerySpec(limit=3))
    assert res.items == []
    assert "A: ValueError" in res.error


def test_jira_source_sorts_by_priority():
    rows = [
        {"key": "A-2", "summary": "low", "priority": "Low", "status": "Open",
         "assignee": "Me", "updated": "2026-11-26T10:00:00"},
        {"key": "A-1", "summary": "high", "priority": "Highest", "status": "In Progress",
         "assignee": "Me", "updated": "2026-11-25T10:00:00"},
    ]
    src = ru.JiraSource(search=lambda jql, max_results=10: rows)
    res = src.fetch(ru.QuerySpec(limit=5))
    assert [i["title"] for i in res.items] == ["A-1 high", "A-2 low"]


class _Exec:
    def __init__(self, value):
        self._value = value

    def execute(self):
        return self._value


class _Messages:
    def __init__(self, listing, msgs):
        self._listing, self._msgs = listing, msgs

    def list(self, **kwargs):
        return _Exec(self._listing)

    def get(self, userId, id, format, metadataHeaders):
        return _Exec(self._msgs[id])


class _Users:
    def __init__(self, listing, msgs):
        self._messages = _Messages(listing, msgs)

    def messages(self):
        return self._messages


class _Service:
    def __init__(self, listing, msgs):
        self._users = _Users(listing, msgs)

    def users(self):
        return self._users


def test_email_source_briefs_unread_messages():
    listing = {"messages": [{"id": "m1"}]}
    msgs = {"m1": {"payload": {"headers": [
        {"name": "From", "value": "alice@example.com"},
        {"name": "Subject", "value": "Invoice"},
        {"name": "Date", "value": "Wed, 26 Nov 2026"},
    ]}}}
    src = ru.EmailSource(service=_Service(listing, msgs))
    res = src.fetch(ru.QuerySpec(limit=5))
    assert res.items[0]["title"] == "Invoice"
    assert res.items[0]["detail"] == "alice@example.com"
    assert res.items[0]["id"] == "m1"


def test_work_source_maps_scan_rows():
    def scan(root, limit):
        return [{"name": "notes.md", "parent": "/x", "kind": "doc",
                 "rel": "2m ago", "path": "/x/notes.md"}]

    src = ru.WorkSource(scan=scan, root="/x")
    res = src.fetch(ru.QuerySpec(limit=5))
    assert res.items[0]["title"] == "notes.md"
    assert res.items[0]["detail"] == "/x"
    assert res.items[0]["when"] == "2m ago"


def test_banking_source_lists_balances_then_transactions():
    src = ru.BankingSource(
        query=lambda limit: [{"type": "sent_or_paid", "amount": "1200.00",
                              "counterparty": "Jane", "transaction_time": "2026-11-26T10:00:00",
                              "reference": "R1"}],
        balances=lambda: [{"account": "M-PESA", "balance": "115.74",
                           "as_of": "2026-11-26T10:01:00"}],
    )
    res = src.fetch(ru.QuerySpec(limit=5))
    assert [i["title"] for i in res.items] == ["M-PESA balance", "sent_or_paid KES 1200.00"]
    assert res.items[0]["detail"] == "KES 115.74"


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------
def _run(coro):
    return asyncio.run(coro)


def _text(result):
    return result.content[0]["text"]


def test_tool_digest_renders_sources(monkeypatch):
    monkeypatch.setattr(ru, "_SOURCES", {})
    ru.register(FakeSource("news", [{"title": "N", "detail": "D", "when": ""}]))
    out = _run(rut.RecentUpdatesTool().execute("c", {"action": "digest", "limit": 3}))
    text = _text(out)
    assert "News:" in text and "• N — D" in text


def test_tool_source_requires_a_source(monkeypatch):
    out = _run(rut.RecentUpdatesTool().execute("c", {"action": "source"}))
    assert out.is_error


def test_tool_sources_action_lists_state(monkeypatch):
    monkeypatch.setattr(ru, "_SOURCES", {})
    ru.register(FakeSource("news", available=True))
    ru.register(FakeSource("jira", available=False))
    text = _text(_run(rut.RecentUpdatesTool().execute("c", {"action": "sources"})))
    assert "- news: available" in text
    assert "- jira: not configured" in text


def test_tool_single_source_selects_it(monkeypatch):
    monkeypatch.setattr(ru, "_SOURCES", {})
    ru.register(FakeSource("news", [{"title": "N"}]))
    ru.register(FakeSource("jira", [{"title": "J"}]))
    text = _text(_run(rut.RecentUpdatesTool().execute(
        "c", {"action": "source", "source": "jira"})))
    assert "Jira:" in text and "News" not in text


# ---------------------------------------------------------------------------
# agent registration (the flag-off regression)
# ---------------------------------------------------------------------------
def _repo_tools_config(monkeypatch):
    from freeda_app.runtime import context

    monkeypatch.setenv("FREEDA_TOOLS_CONFIG",
                       str(Path(ru.__file__).with_name("freeda_tools.json")))
    context.reload_tool_config(force=True)


def test_agent_hides_the_tool_when_the_flag_is_off(monkeypatch):
    _repo_tools_config(monkeypatch)
    monkeypatch.delenv(ru.ENV_FLAG, raising=False)
    from freeda_app.cli import agent

    names = {t.name for t in agent.select_tools({}, {}, mode="chat")[0]}
    assert "recent_updates" not in names


def test_agent_offers_the_tool_when_the_flag_is_on(monkeypatch):
    _repo_tools_config(monkeypatch)
    monkeypatch.setenv(ru.ENV_FLAG, "1")
    from freeda_app.cli import agent

    names = {t.name for t in agent.select_tools({}, {}, mode="chat")[0]}
    assert "recent_updates" in names


def test_chat_mode_default_includes_the_tool_name():
    """The in-code chat default matches the shipped ``freeda_tools.json``."""
    from freeda_app.runtime import context

    assert "recent_updates" in (context.DEFAULT_MODE_TOOL_NAMES.get("chat") or [])

