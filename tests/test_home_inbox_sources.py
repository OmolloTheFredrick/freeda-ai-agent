"""The Gmail source tests for the home inbox.

Split out of ``test_home_inbox`` (file-length ratchet): the flag behaviour and
the source-level tests over the fake Gmail service. The fake service family
stays in ``test_home_inbox`` (the widget tests use it too) and is imported here.
"""
from __future__ import annotations

import pytest

from freeda_app.integrations import gmail_inbox

from test_home_inbox import _msg, _service  # noqa: F401 — used by the tests below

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
    from freeda_app.integrations import gmail_client

    def boom():
        raise RuntimeError("nope")

    monkeypatch.setattr(gmail_client, "is_configured", boom)
    monkeypatch.setattr(gmail_client, "setup_hint", boom)
    assert gmail_inbox.available() is False
    assert "RuntimeError" in gmail_inbox.setup_hint()


def test_the_email_source_uses_the_read_layer(monkeypatch):
    from freeda_app.shared import recent_updates as ru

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

