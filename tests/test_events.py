"""The owner event bus (``freeda_core.events``) and the ``notification.added`` emit."""
from __future__ import annotations

import sys
import types

import pytest

from freeda_core import access, events, notifications as store

OWNER = access.OWNER_LOCAL


@pytest.fixture(autouse=True)
def clean_bus(monkeypatch):
    """A fresh bus per test; both flags unset unless the test sets them."""
    monkeypatch.delenv("FREEDA_EVENTS", raising=False)
    monkeypatch.delenv("FREEDA_EVENT_HOOKS", raising=False)
    events.clear()
    yield
    events.clear()


@pytest.fixture
def notif_path(tmp_path, monkeypatch):
    path = tmp_path / "notifications.json"
    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(path))
    return path


def _collector(sink):
    def fn(kind, payload):
        sink.append((kind, payload))
    return fn


def test_bus_is_off_by_default():
    seen = []
    events.subscribe(events.ALL, _collector(seen))
    assert events.emit("notification.added", notification={"id": "n_1"}) == 0
    assert seen == []


def test_emit_delivers_to_kind_and_wildcard(monkeypatch):
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    exact, every = [], []
    events.subscribe("notification.added", _collector(exact))
    events.subscribe(events.ALL, _collector(every))
    ran = events.emit("notification.added", notification={"id": "n_1"})
    assert ran == 2
    assert exact[0][0] == "notification.added"
    assert exact[0][1]["notification"]["id"] == "n_1"
    assert every == exact


def test_emit_skips_other_kinds(monkeypatch):
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    seen = []
    events.subscribe("reminder.due", _collector(seen))
    assert events.emit("notification.added", notification={}) == 0
    assert seen == []


def test_a_raising_handler_does_not_stop_the_rest(monkeypatch):
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    seen = []

    def boom(kind, payload):
        raise RuntimeError("nope")

    events.subscribe(events.ALL, boom)
    events.subscribe(events.ALL, _collector(seen))
    assert events.emit("notification.added", notification={}) == 2
    assert len(seen) == 1


def test_subscribe_is_idempotent(monkeypatch):
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    seen = []
    fn = _collector(seen)
    events.subscribe(events.ALL, fn)
    events.subscribe(events.ALL, fn)
    assert events.emit("x") == 1


def test_load_hooks_imports_a_module_function(monkeypatch):
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    seen = []
    fake = types.ModuleType("fake_hook_mod")
    fake.on_event = _collector(seen)
    monkeypatch.setitem(sys.modules, "fake_hook_mod", fake)
    assert events.load_hooks("fake_hook_mod:on_event") == ["fake_hook_mod:on_event"]
    events.emit("notification.added", notification={})
    assert len(seen) == 1
    # a second load of the same spec is a no-op
    assert events.load_hooks("fake_hook_mod:on_event") == []


def test_load_hooks_needs_the_flag_and_tolerates_bad_specs(monkeypatch):
    assert events.load_hooks("no.such.module:nope") == []  # flag off: nothing loads
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    assert events.load_hooks("no.such.module:nope") == []  # bad spec: reported, not raised


def test_notification_add_emits_when_enabled(monkeypatch, notif_path):
    monkeypatch.setenv("FREEDA_EVENTS", "1")
    seen = []
    events.subscribe(events.ALL, _collector(seen))
    item = store.add(OWNER, "Hello", "world", now=1000)
    assert len(seen) == 1
    kind, payload = seen[0]
    assert kind == "notification.added"
    assert payload["notification"]["id"] == item["id"]


def test_notification_add_is_silent_when_disabled(notif_path):
    seen = []
    events.subscribe(events.ALL, _collector(seen))
    store.add(OWNER, "Hello", now=1000)
    assert seen == []
