"""The Home Gmail inbox: the read layer and the widget render (fake service).

``FREEDA_HOME_INBOX`` is off by default; these tests turn it on explicitly and
never touch the network. The read layer is exercised with a scripted service,
the way ``tests/test_career_inbox.py`` does.
"""
from __future__ import annotations

import time

import pytest

import gmail_inbox


# ---------------------------------------------------------------------------
# Flag
# ---------------------------------------------------------------------------
def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv(gmail_inbox.ENV_FLAG, raising=False)
    assert gmail_inbox.enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_flag_accepts_true_words(monkeypatch, value):
    monkeypatch.setenv(gmail_inbox.ENV_FLAG, value)
    assert gmail_inbox.enabled() is True


# ---------------------------------------------------------------------------
# Fake Gmail service
# ---------------------------------------------------------------------------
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


def _msg(sender, subject, date="Wed, 26 Nov 2026 10:00:00 +0300", snippet=""):
    return {"snippet": snippet, "payload": {"headers": [
        {"name": "From", "value": sender},
        {"name": "Subject", "value": subject},
        {"name": "Date", "value": date},
    ]}}


def _service(rows):
    listing = {"messages": [{"id": mid} for mid in rows]}
    return _Service(listing, rows)


def test_items_returns_newest_unread_rows():
    svc = _service({
        "m1": _msg("alice@example.com", "Invoice", snippet="Please review"),
        "m2": _msg("bob@example.com", "Standup"),
    })
    rows = gmail_inbox.items(limit=5, service=svc)
    assert [r["id"] for r in rows] == ["m1", "m2"]
    assert rows[0]["sender"] == "alice@example.com"
    assert rows[0]["subject"] == "Invoice"
    assert rows[0]["snippet"] == "Please review"
    assert rows[0]["ts"] > 0


class _Boom:
    def users(self):
        raise RuntimeError("no network")


def test_fetch_never_raises_and_reports_a_reason():
    rows, error = gmail_inbox.fetch(service=_Boom())
    assert rows == []
    assert "no network" in error
    # ``items`` swallows the reason and returns just the (empty) rows.
    assert gmail_inbox.items(service=_Boom()) == []


def test_available_and_hint_never_raise(monkeypatch):
    import gmail_client

    def boom():
        raise RuntimeError("nope")

    monkeypatch.setattr(gmail_client, "is_configured", boom)
    monkeypatch.setattr(gmail_client, "setup_hint", boom)
    assert gmail_inbox.available() is False
    assert "RuntimeError" in gmail_inbox.setup_hint()


def test_the_email_source_uses_the_read_layer(monkeypatch):
    import recent_updates as ru

    captured = {}

    def fake_fetch(limit=5, query="", *, service=None):
        captured["query"] = query
        return ([{"id": "m1", "sender": "alice@example.com", "subject": "Invoice",
                  "snippet": "", "when": "Wed, 26 Nov 2026 10:00:00 +0300", "ts": 1.0}], "")

    monkeypatch.setattr(gmail_inbox, "fetch", fake_fetch)
    res = ru.EmailSource(service=object()).fetch(ru.QuerySpec(limit=5))
    assert res.items[0]["title"] == "Invoice"
    assert res.items[0]["detail"] == "alice@example.com"
    assert res.items[0]["id"] == "m1"
    # The source keeps its own needs-action query.
    assert captured["query"] == ru.EMAIL_NEEDS_ACTION_QUERY


# ---------------------------------------------------------------------------
# The widget render
# ---------------------------------------------------------------------------
@pytest.fixture()
def inbox_cache():
    """Reset the module cache so a test never sees another test's rows."""
    import workspace

    def reset():
        with workspace._INBOX_LOCK:
            workspace._INBOX_CACHE.update(
                {"at": 0.0, "rows": [], "error": "", "status": "cold"})

    reset()
    yield workspace
    reset()


def _on(monkeypatch, rows):
    monkeypatch.setenv(gmail_inbox.ENV_FLAG, "1")
    monkeypatch.setattr(gmail_inbox, "available", lambda: True)
    monkeypatch.setattr(gmail_inbox, "fetch",
                        lambda **kw: (rows, ""))


def test_live_rows_render_when_the_flag_is_on(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "alice@example.com",
                       "subject": "Invoice please", "snippet": "Review",
                       "when": "Wed, 26 Nov 2026 10:00:00 +0300", "ts": time.time()}])
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "Invoice please" in page
    assert "alice@example.com" in page
    assert 'https://mail.google.com/mail/u/0/#inbox/m1' in page
    assert 'data-mode="live"' in page
    assert "1 unread" in page
    assert 'data-refresh="0"' in page          # the cache is fresh


def test_a_scripting_subject_is_escaped(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "mallory@evil.test",
                       "subject": "<script>alert(1)</script>", "snippet": "",
                       "when": "", "ts": 0.0}])
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<script>alert(1)</script>" not in page


def test_unconfigured_shows_the_setup_hint(inbox_cache, monkeypatch):
    monkeypatch.setenv(gmail_inbox.ENV_FLAG, "1")
    monkeypatch.setattr(gmail_inbox, "available", lambda: False)
    monkeypatch.setattr(gmail_inbox, "setup_hint", lambda: "Connect Gmail first")
    page = inbox_cache.WorkspaceApi().home_html()
    assert "Connect Gmail first" in page
    assert 'data-mode="live"' in page
    assert "Not set up" in page


def test_a_cold_cache_asks_the_page_to_refresh(inbox_cache, monkeypatch):
    _on(monkeypatch, [])
    page = inbox_cache.WorkspaceApi().home_html()
    assert 'data-mode="live"' in page
    assert 'data-refresh="1"' in page
    assert "Loading your inbox" in page


def test_flag_off_keeps_the_demo_body(inbox_cache, monkeypatch):
    monkeypatch.delenv(gmail_inbox.ENV_FLAG, raising=False)
    page = inbox_cache.WorkspaceApi().home_html()
    assert 'data-mode="demo"' in page
    assert "3 Unread" in page
    assert "Needs a reply" in page
    assert "<!--FREEDA_INBOX" not in page       # every inbox marker was replaced


def test_inbox_refresh_is_a_noop_when_the_flag_is_off(inbox_cache, monkeypatch):
    monkeypatch.delenv(gmail_inbox.ENV_FLAG, raising=False)
    out = inbox_cache.WorkspaceApi().inbox_refresh()
    assert out["ok"] is False


def test_inbox_refresh_fills_the_cache(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "a@b.c", "subject": "Hi",
                       "snippet": "", "when": "", "ts": 0.0}])
    out = inbox_cache.WorkspaceApi().inbox_refresh()
    assert out["ok"] is True and out["count"] == 1
    assert "Hi" in inbox_cache.WorkspaceApi().home_html()


class _FlakyMessages:
    """Fails the first list with a socket read timeout, then succeeds."""

    def __init__(self):
        self.calls = 0

    def list(self, **kwargs):
        self.calls += 1
        attempt = self.calls

        class _Exec:
            def execute(self):
                if attempt == 1:
                    raise TimeoutError("The read operation timed out")
                return {"messages": [{"id": "m1"}]}

        return _Exec()

    def get(self, userId, id, format, metadataHeaders):
        class _Exec:
            def execute(self):
                return {"snippet": "hi", "payload": {"headers": [
                    {"name": "From", "value": "a@b.c"},
                    {"name": "Subject", "value": "Retried"},
                    {"name": "Date", "value": "Wed, 26 Nov 2026 10:00:00 +0300"}]}}

        return _Exec()


class _FlakyUsers:
    def __init__(self):
        self._messages = _FlakyMessages()

    def messages(self):
        return self._messages


class _FlakyService:
    def __init__(self):
        self._users = _FlakyUsers()

    def users(self):
        return self._users


def test_fetch_retries_once_after_a_transient_timeout():
    rows, error = gmail_inbox.fetch(limit=5, service=_FlakyService())
    assert error == ""
    assert [r["subject"] for r in rows] == ["Retried"]
