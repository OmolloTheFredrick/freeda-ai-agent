"""The Home Gmail inbox: the read layer and the widget render (fake service).

``FREEDA_HOME_INBOX`` is off by default; these tests turn it on explicitly and
never touch the network. The read layer is exercised with a scripted service,
the way ``tests/test_career_inbox.py`` does.
"""
from __future__ import annotations

import time
import json

import pytest

from freeda_app.integrations import gmail_inbox
from freeda_app.integrations import outlook_inbox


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


# ---------------------------------------------------------------------------
# The widget render
# ---------------------------------------------------------------------------
@pytest.fixture()
def inbox_cache(monkeypatch):
    """Reset the module caches; default the widget to Gmail-only.

    ``.env`` turns ``FREEDA_OFFICE_365`` on, so clear it here — a test that wants
    the merged Outlook view calls ``_on_outlook``.
    """
    from freeda_app.surfaces import workspace
    from freeda_app.integrations import m365_session

    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)

    def reset():
        with workspace._INBOX_LOCK:
            workspace._INBOX_CACHE.update(
                {"at": 0.0, "rows": [], "error": "", "status": "cold"})
        with workspace._OUTLOOK_INBOX_LOCK:
            workspace._OUTLOOK_INBOX_CACHE.update(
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


# ---------------------------------------------------------------------------
# Outlook read layer
# ---------------------------------------------------------------------------
def _o365(messages, seen=None):
    """A fake ``call_text`` returning an ``o365_list_mail`` payload."""
    def call(tool, args):
        if seen is not None:
            seen.append(tool)
        return json.dumps({"elements": messages, "total_mails": len(messages)})
    return call


def _o_msg(subject, ts="2026-12-14 09:00:00", is_read=False,
           url="https://outlook.office.com/mail/id/1"):
    return {"email_id": "o1", "from_name": "Outlook Sender", "from_email": "s@outlook.com",
            "subject": subject, "body_preview": "preview", "local_timestamp": ts,
            "is_read": is_read, "outlook_url": url}


def test_outlook_fetch_returns_rows_newest_first_keeping_read():
    msgs = [
        _o_msg("Older", ts="2026-12-14 08:00:00"),
        _o_msg("Read one", ts="2026-12-14 10:00:00", is_read=True),
        _o_msg("Newer", ts="2026-12-14 09:30:00"),
    ]
    seen = []
    rows, error = outlook_inbox.fetch(limit=5, session=_o365(msgs, seen))
    assert error == ""
    assert seen == ["o365_list_mail"]                              # the lists tool, not search
    assert [r["subject"] for r in rows] == ["Read one", "Newer", "Older"]   # newest first
    assert [r["read"] for r in rows] == [True, False, False]               # read kept + flagged
    assert rows[0]["source"] == "outlook"
    assert rows[0]["url"].startswith("https://outlook")


def test_outlook_fetch_never_raises():
    def boom(tool, args):
        raise RuntimeError("no session")

    rows, error = outlook_inbox.fetch(session=boom)
    assert rows == [] and "no session" in error


def test_outlook_needs_both_flags(monkeypatch):
    from freeda_app.integrations import m365_session

    monkeypatch.setenv(gmail_inbox.ENV_FLAG, "1")
    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    assert outlook_inbox.enabled() is False
    monkeypatch.setenv(m365_session.ENV_FLAG, "1")
    assert outlook_inbox.enabled() is True


# ---------------------------------------------------------------------------
# The merged widget
# ---------------------------------------------------------------------------
def _on_outlook(monkeypatch, rows):
    monkeypatch.setenv("FREEDA_OFFICE_365", "1")
    monkeypatch.setattr(outlook_inbox, "enabled", lambda: True)
    monkeypatch.setattr(outlook_inbox, "available", lambda: True)
    monkeypatch.setattr(outlook_inbox, "fetch", lambda **kw: (rows, ""))


def test_outlook_rows_merge_when_both_flags_are_on(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "g@x.com", "subject": "Gmail one",
                       "snippet": "", "when": "", "ts": time.time()}])
    _on_outlook(monkeypatch, [{"id": "o1", "sender": "o@x.com", "subject": "Outlook one",
                               "snippet": "", "when": "", "ts": time.time() + 1,
                               "source": "outlook",
                               "url": "https://outlook.office.com/mail/id/1"}])
    inbox_cache._inbox_cache_fetch()
    inbox_cache._outlook_inbox_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "Gmail one" in page and "Outlook one" in page
    assert "https://outlook.office.com/mail/id/1" in page
    assert ">Outlook</span>" in page
    assert "2 unread" in page


def test_outlook_off_keeps_the_gmail_only_view(inbox_cache, monkeypatch):
    from freeda_app.integrations import m365_session

    monkeypatch.delenv(m365_session.ENV_FLAG, raising=False)
    _on(monkeypatch, [{"id": "m1", "sender": "g@x.com", "subject": "Only gmail",
                       "snippet": "", "when": "", "ts": time.time()}])
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "Only gmail" in page
    assert ">Outlook</span>" not in page
    assert "1 unread" in page


def test_gmail_rows_carry_a_gmail_pill(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "g@x.com", "subject": "Pill me",
                       "snippet": "", "when": "", "ts": time.time()}])
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert ">Gmail</span>" in page                 # a pill like the Outlook rows
    assert ">Outlook</span>" not in page


def test_outlook_rows_are_escaped(inbox_cache, monkeypatch):
    _on(monkeypatch, [])
    _on_outlook(monkeypatch, [{"id": "o1", "sender": "e@x.com",
                               "subject": "<b>hi</b>", "snippet": "",
                               "when": "", "ts": 0.0, "source": "outlook",
                               "url": "https://outlook.office.com/mail/id/x"}])
    inbox_cache._inbox_cache_fetch()
    inbox_cache._outlook_inbox_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "&lt;b&gt;hi&lt;/b&gt;" in page and "<b>hi</b>" not in page


def test_inbox_refresh_counts_outlook_too(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "a@b.c", "subject": "Hi",
                       "snippet": "", "when": "", "ts": 0.0}])
    _on_outlook(monkeypatch, [{"id": "o1", "sender": "o@x.com", "subject": "Yo",
                               "snippet": "", "when": "", "ts": 0.0,
                               "source": "outlook", "url": ""}])
    out = inbox_cache.WorkspaceApi().inbox_refresh()
    assert out["ok"] is True and out["count"] == 2


# ---------------------------------------------------------------------------
# The expandable list (scope §13): 5 in mini, "Show more" to a scrollable 15
# ---------------------------------------------------------------------------
def _rows(n, *, read_after=None):
    out = []
    for i in range(n):
        out.append({"id": f"m{i}", "sender": f"s{i}@x.com", "subject": f"Subject {i}",
                    "snippet": "", "when": "", "ts": float(1000 - i),
                    "read": read_after is not None and i >= read_after})
    return out


def test_show_more_button_and_hidden_extras(inbox_cache, monkeypatch):
    _on(monkeypatch, _rows(7))
    inbox_cache._inbox_cache_fetch()
    out = inbox_cache._gmail_inbox_html()
    assert out["rows"].count("inbox-mail-row") == 7
    assert out["rows"].count("inbox-extra hidden") == 2      # 7 - preview 5
    assert 'id="inboxMoreBtn"' in out["more"] and "Show more" in out["more"]


def test_five_or_fewer_has_no_show_more(inbox_cache, monkeypatch):
    _on(monkeypatch, _rows(3))
    inbox_cache._inbox_cache_fetch()
    out = inbox_cache._gmail_inbox_html()
    assert out["rows"].count("inbox-mail-row") == 3
    assert out["more"] == ""


def test_the_list_is_capped_at_fifteen(inbox_cache, monkeypatch):
    _on(monkeypatch, _rows(20))
    inbox_cache._inbox_cache_fetch()
    out = inbox_cache._gmail_inbox_html()
    assert out["rows"].count("inbox-mail-row") == 15
    assert out["rows"].count("inbox-extra hidden") == 10     # 15 - preview 5


def test_newest_read_is_included_but_unread_come_first(inbox_cache, monkeypatch):
    rows = _rows(3) + [{"id": "r1", "sender": "r@x.com", "subject": "Read offer",
                        "snippet": "", "when": "", "ts": 9999.0, "read": True}]
    _on(monkeypatch, rows)
    inbox_cache._inbox_cache_fetch()
    out = inbox_cache._gmail_inbox_html()
    body = out["rows"]
    assert "Read offer" in body                               # read mail is included
    assert "opacity-70" in body                               # ... and dimmed
    assert body.index("Subject 0") < body.index("Read offer")  # unread before read
    assert out["badge"] == "3 unread"


def test_home_html_replaces_the_more_marker(inbox_cache, monkeypatch):
    _on(monkeypatch, _rows(8))
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "<!--FREEDA_INBOX_MORE-->" not in page
    assert 'id="inboxMoreBtn"' in page


def test_the_toggle_and_persistence_are_wired(inbox_cache):
    page = inbox_cache._home_page()
    assert "<!--FREEDA_INBOX_MORE-->" in page
    assert "getElementById('inboxMoreBtn')" in page
    assert "function setInboxExpanded" in page
    assert "freedaInboxExpanded" in page                      # remembered across a render
    assert "inbox-expanded" in page


# ---------------------------------------------------------------------------
# Fair merge (2026-12-15): both inboxes show, each newest-first
# ---------------------------------------------------------------------------
def _gmail_rows(n, *, start_ts=5000.0):
    return [{"id": f"g{i}", "sender": f"g{i}@x.com", "subject": f"Gmail {i}",
             "snippet": "", "when": "", "ts": start_ts - i, "read": False}
            for i in range(n)]


def _outlook_rows(n, *, start_ts=1000.0):
    return [{"id": f"o{i}", "sender": f"o{i}@x.com", "subject": f"Outlook {i}",
             "snippet": "", "when": "", "ts": start_ts - i, "read": False,
             "source": "outlook",
             "url": f"https://outlook.office.com/mail/id/o{i}"}
            for i in range(n)]


def test_merge_interleaves_the_two_sources():
    from freeda_app.surfaces import workspace

    merged = workspace._merge_inbox_sources(
        [_gmail_rows(2, start_ts=5000.0), _outlook_rows(2, start_ts=1000.0)], 15)
    assert [r["id"] for r in merged] == ["g0", "o0", "g1", "o1"]


def test_merge_keeps_a_single_source_in_its_own_order():
    from freeda_app.surfaces import workspace

    merged = workspace._merge_inbox_sources([_gmail_rows(3, start_ts=5000.0)], 15)
    assert [r["id"] for r in merged] == ["g0", "g1", "g2"]


def test_merge_orders_unread_before_read_within_a_source():
    from freeda_app.surfaces import workspace

    rows = [{"id": "read-newer", "ts": 9000.0, "read": True},
            {"id": "unread", "ts": 1000.0, "read": False}]
    merged = workspace._merge_inbox_sources([rows], 5)
    assert [r["id"] for r in merged] == ["unread", "read-newer"]


def test_both_inboxes_show_even_when_gmail_is_newer(inbox_cache, monkeypatch):
    # 15 newer Gmail rows would crowd 3 older Outlook rows out of a pure time sort.
    _on(monkeypatch, _gmail_rows(15, start_ts=5000.0))
    _on_outlook(monkeypatch, _outlook_rows(3, start_ts=1000.0))
    inbox_cache._inbox_cache_fetch()
    inbox_cache._outlook_inbox_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert page.count(">Outlook</span>") == 3        # the quiet inbox is not hidden
    assert "Gmail 0" in page
    assert "15 unread" in page                        # 12 Gmail + 3 Outlook shown


def test_the_merged_list_still_caps_at_fifteen(inbox_cache, monkeypatch):
    _on(monkeypatch, _gmail_rows(15, start_ts=5000.0))
    _on_outlook(monkeypatch, _outlook_rows(15, start_ts=1000.0))
    inbox_cache._inbox_cache_fetch()
    inbox_cache._outlook_inbox_fetch()
    out = inbox_cache._gmail_inbox_html()
    assert out["rows"].count("inbox-mail-row") == 15
    assert out["rows"].count(">Outlook</span>") >= 7  # interleaved, not crowded out


# ---------------------------------------------------------------------------
# A rejected sign-in shows a reconnect hint, not a raw read error
# ---------------------------------------------------------------------------
def test_error_note_passes_the_reconnect_hint_through():
    assert gmail_inbox.error_note(gmail_inbox.REAUTH_HINT) == gmail_inbox.REAUTH_HINT
    assert gmail_inbox.error_note("TimeoutError: boom").startswith("Could not read Gmail:")


def test_fetch_maps_a_rejected_token_to_the_hint(monkeypatch):
    from freeda_app.integrations import gmail_client

    def boom():
        raise gmail_client.ReauthRequired(gmail_client.REAUTH_HINT)

    monkeypatch.setattr(gmail_client, "build_service", boom)
    rows, error = gmail_inbox.fetch()
    assert rows == [] and error == gmail_inbox.REAUTH_HINT


def test_a_rejected_sign_in_shows_the_reconnect_hint(inbox_cache, monkeypatch):
    monkeypatch.setenv(gmail_inbox.ENV_FLAG, "1")
    monkeypatch.setattr(gmail_inbox, "available", lambda: True)
    monkeypatch.setattr(gmail_inbox, "fetch",
                        lambda **kw: ([], gmail_inbox.REAUTH_HINT))
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "Gmail needs reconnecting" in page
    assert "gmail_client.py auth" in page
    assert "Could not read Gmail:" not in page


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


# ---------------------------------------------------------------------------
# Transport resilience: serialise, rebuild on error, batch the gets
# ---------------------------------------------------------------------------
def test_fetch_rebuilds_the_client_after_a_transport_error(monkeypatch):
    import ssl

    from freeda_app.integrations import gmail_client

    good = _service({"m1": _msg("a@b.c", "Hi")})
    state = {"builds": 0, "resets": 0}

    class _SslBoom:
        def users(self):
            raise ssl.SSLError("[SSL] record layer failure (_ssl.c:2580)")

    def fake_build():
        state["builds"] += 1
        return _SslBoom() if state["builds"] == 1 else good

    monkeypatch.setattr(gmail_client, "build_service", fake_build)
    monkeypatch.setattr(
        gmail_client, "reset_service",
        lambda: state.__setitem__("resets", state["resets"] + 1))

    rows, error = gmail_inbox.fetch(limit=5)
    assert error == ""
    assert [r["subject"] for r in rows] == ["Hi"]
    assert state["builds"] == 2   # a fresh client was built for the retry
    assert state["resets"] == 1   # the stale one was dropped first


class _BatchRequest:
    def __init__(self, mid, msgs):
        self._mid, self._msgs = mid, msgs


class _Batch:
    def __init__(self, callback, msgs):
        self._callback, self._msgs = callback, msgs
        self.ids: list[str] = []
        self.executed = 0

    def add(self, request, request_id=None, callback=None):
        self.ids.append(request_id)

    def execute(self):
        self.executed += 1
        for mid in self.ids:
            self._callback(mid, self._msgs[mid], None)


class _BatchMessages(_Messages):
    def get(self, userId, id, format, metadataHeaders):
        return _BatchRequest(id, self._msgs)


class _BatchUsers:
    def __init__(self, listing, msgs):
        self._messages = _BatchMessages(listing, msgs)
        self.batch = None

    def messages(self):
        return self._messages

    def new_batch_http_request(self, callback=None):
        self.batch = _Batch(callback, self._messages._msgs)
        return self.batch


class _BatchService:
    def __init__(self, listing, msgs):
        self._users = _BatchUsers(listing, msgs)

    def users(self):
        return self._users


def test_fetch_batches_the_metadata_gets_into_one_request():
    listing = {"messages": [{"id": "m1"}, {"id": "m2"}, {"id": "m3"}]}
    msgs = {"m1": _msg("a@b.c", "One"), "m2": _msg("d@e.f", "Two"),
            "m3": _msg("g@h.i", "Three")}
    svc = _BatchService(listing, msgs)
    rows, error = gmail_inbox.fetch(limit=5, service=svc)
    assert error == ""
    assert [r["subject"] for r in rows] == ["One", "Two", "Three"]
    assert svc.users().batch.executed == 1          # one batch, not three gets
    assert svc.users().batch.ids == ["m1", "m2", "m3"]


def test_fetch_uses_one_get_each_without_batch_support():
    svc = _service({"m1": _msg("a@b.c", "Hi")})      # no new_batch_http_request
    rows, error = gmail_inbox.fetch(limit=5, service=svc)
    assert error == "" and [r["subject"] for r in rows] == ["Hi"]


def test_gmail_reads_are_serialized(monkeypatch):
    import threading

    monkeypatch.setattr(gmail_inbox, "_FETCH_ATTEMPTS", 1)
    svc = _service({"m1": _msg("a@b.c", "Hi")})
    first_in = threading.Event()
    release = threading.Event()
    active = {"n": 0}
    overlaps = []

    def blocking(users, ids):
        if active["n"] > 0:
            overlaps.append("overlap")   # a second read entered while one was active
        active["n"] += 1
        try:
            first_in.set()
            release.wait(3)
        finally:
            active["n"] -= 1
        return []

    monkeypatch.setattr(gmail_inbox, "_messages_metadata", blocking)

    first = threading.Thread(target=gmail_inbox.fetch, kwargs={"service": svc})
    first.start()
    assert first_in.wait(2)              # the first read holds the critical section
    second = threading.Thread(target=gmail_inbox.fetch, kwargs={"service": svc})
    second.start()
    time.sleep(0.2)                      # give the second read a chance to (wrongly) enter
    release.set()
    first.join(3)
    second.join(3)
    assert overlaps == []                # the lock kept the reads from overlapping


def test_a_failed_read_keeps_the_last_good_rows(inbox_cache, monkeypatch):
    _on(monkeypatch, [{"id": "m1", "sender": "a@b.c", "subject": "Kept",
                       "snippet": "", "when": "", "ts": time.time()}])
    inbox_cache._inbox_cache_fetch()
    assert "Kept" in inbox_cache.WorkspaceApi().home_html()

    monkeypatch.setattr(
        gmail_inbox, "fetch",
        lambda **kw: ([], "SSLError: [SSL] record layer failure (_ssl.c:2580)"))
    inbox_cache._inbox_cache_fetch()
    page = inbox_cache.WorkspaceApi().home_html()
    assert "Kept" in page                        # the row is not blanked
    assert "Gmail refresh failed" in page        # the failure is noted softly
    assert "Could not read Gmail:" not in page


def test_reset_service_closes_and_clears_the_cached_client(monkeypatch):
    from freeda_app.integrations import gmail_client

    class _Http:
        def __init__(self):
            self.closed = 0

        def close(self):
            self.closed += 1

    class _Auth:
        def __init__(self, http):
            self.http = http

    inner = _Http()
    monkeypatch.setattr(gmail_client, "_SERVICE", object())
    monkeypatch.setattr(gmail_client, "_SERVICE_HTTP", _Auth(inner))

    gmail_client.reset_service()

    assert gmail_client._SERVICE is None
    assert gmail_client._SERVICE_HTTP is None
    assert inner.closed == 1
