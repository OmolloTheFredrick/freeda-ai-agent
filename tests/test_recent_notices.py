"""Live notices (R2): shaping, dedupe, first-run seeding, the gateway hook."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone

from aiohttp.test_utils import TestClient, TestServer

from freeda_app.integrations import mpesa_gateway
from freeda_app.integrations import mpesa_store
from freeda_app.shared import recent_notices as rn
from freeda_app.shared import recent_updates as ru


# ---------------------------------------------------------------------------
# Flag and config
# ---------------------------------------------------------------------------
def test_banners_follow_the_parent_flag(monkeypatch):
    monkeypatch.delenv(ru.ENV_FLAG, raising=False)
    assert rn.enabled() is False
    monkeypatch.setenv(ru.ENV_FLAG, "1")
    assert rn.enabled() is True


def test_interval_floor_and_bad_value(monkeypatch):
    monkeypatch.setenv(rn.ENV_INTERVAL, "5")
    assert rn.interval() == 60
    monkeypatch.setenv(rn.ENV_INTERVAL, "nonsense")
    assert rn.interval() == rn.DEFAULT_INTERVAL


def test_configured_sources(monkeypatch):
    monkeypatch.setenv(rn.ENV_SOURCES, "email, jira")
    assert rn.configured_sources() == ("email", "jira")
    monkeypatch.setenv(rn.ENV_SOURCES, "")
    assert rn.configured_sources() == rn.DEFAULT_SOURCES


# ---------------------------------------------------------------------------
# Shaping
# ---------------------------------------------------------------------------
def test_banking_notice_carries_derived_fields_only():
    notice = rn.banking_notice({
        "reference": "R1", "type": "sent_or_paid", "amount": "1200.00",
        "counterparty": "Jane", "transaction_time": "2026-11-27T10:00:00",
    })
    assert notice["label"] == "M-PESA · sent_or_paid KES 1200.00"
    assert notice["detail"] == "Jane"
    assert notice["key"] == "banking:R1"
    assert notice["icon"] == "banknote"
    assert rn.banking_notice(None) is None


def test_email_and_jira_notice_labels():
    email = rn.notice_for_item("email", {"title": "Invoice", "detail": "alice@x.com", "key": "m1"})
    assert email["label"] == "New mail: Invoice"
    assert email["detail"] == "alice@x.com"
    jira = rn.notice_for_item("jira", {
        "title": "A-1 Fix login", "detail": "High · In Progress", "key": "A-1",
        "status": "In Progress"})
    assert jira["label"] == "Jira A-1: In Progress"


# ---------------------------------------------------------------------------
# Poll: seeding, dedupe, transitions
# ---------------------------------------------------------------------------
class _Fake(ru.Source):
    name = "email"

    def __init__(self, items):
        self._items = list(items)

    def fetch(self, spec):
        return ru.SourceResult(self.name, list(self._items))


def test_first_poll_seeds_silently_then_a_new_item_notifies(monkeypatch, tmp_path):
    monkeypatch.setenv(rn.ENV_STATE, str(tmp_path / "n.json"))
    src = _Fake([{"title": "Old", "detail": "a", "key": "m1"}])
    assert rn.poll(sources=[src]) == []          # first run seeds, no banner
    src._items.append({"title": "New", "detail": "b", "key": "m2"})
    notices = rn.poll(sources=[src])
    assert [n["label"] for n in notices] == ["New mail: New"]


def test_a_seen_item_is_not_renotified(monkeypatch, tmp_path):
    monkeypatch.setenv(rn.ENV_STATE, str(tmp_path / "n.json"))
    src = _Fake([{"title": "A", "detail": "x", "key": "m1"}])
    rn.poll(sources=[src])                        # seed
    src._items = [{"title": "B", "detail": "y", "key": "m2"}]
    assert len(rn.poll(sources=[src])) == 1
    assert rn.poll(sources=[src]) == []           # nothing changed


def test_a_changed_signature_renotifies(monkeypatch, tmp_path):
    monkeypatch.setenv(rn.ENV_STATE, str(tmp_path / "n.json"))
    src = _Fake([{"title": "A-1 Fix", "detail": "High · To Do", "key": "A-1",
                  "status": "To Do"}])
    src.name = "jira"
    rn.poll(sources=[src])                        # seed
    src._items = [{"title": "A-1 Fix", "detail": "High · In Progress", "key": "A-1",
                   "status": "In Progress"}]
    notices = rn.poll(sources=[src])
    assert [n["label"] for n in notices] == ["Jira A-1: In Progress"]


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------
def test_emit_delivers_to_both_sinks():
    pushed, notified = [], []
    notice = rn.notice_for_item("email", {"title": "T", "detail": "D", "key": "k"})
    sent = rn.emit([notice],
                   push=lambda name, payload: pushed.append((name, payload)),
                   notify=lambda n: notified.append(n))
    assert sent == 1
    assert pushed[0][0] == "notice" and pushed[0][1]["label"] == "New mail: T"
    assert notified[0]["key"] == "email:k"


def test_emit_survives_a_broken_sink():
    def boom(*_a, **_k):
        raise RuntimeError("no")

    notice = rn.notice_for_item("email", {"title": "T", "key": "k"})
    assert rn.emit([notice], push=boom, notify=boom) == 1


def test_desktop_notify_honours_the_opt_out(monkeypatch):
    import subprocess

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    monkeypatch.setenv(rn.ENV_DESKTOP, "0")
    rn.desktop_notify({"label": "x"})
    assert calls == []


def test_desktop_notify_prefers_a_freeda_bundle_identity(monkeypatch, tmp_path):
    """A banner posted through Freeda's bundle keeps Freeda's name and icon."""
    import subprocess

    fake_python = tmp_path / "Python"
    fake_python.write_text("")
    helper = tmp_path / "notify_helper.py"
    helper.write_text("")
    monkeypatch.setattr(rn, "_freeda_app_python", lambda: fake_python)
    monkeypatch.setattr(rn, "_NOTIFY_HELPER", helper)
    monkeypatch.delenv(rn.ENV_DESKTOP, raising=False)
    calls = []
    monkeypatch.setattr(
        subprocess, "run",
        lambda *a, **k: calls.append((a, k)) or subprocess.CompletedProcess(a, 0))

    rn.desktop_notify({"label": "New mail: T", "detail": "from A"})

    assert len(calls) == 1
    argv = calls[0][0][0]
    assert argv[0] == str(fake_python) and argv[1] == str(helper)
    assert argv[2] == "Freeda"
    assert "New mail: T" in argv[3] and "from A" in argv[3]


def test_desktop_notify_falls_back_to_osascript_without_a_freeda_bundle(monkeypatch):
    import subprocess

    monkeypatch.setattr(rn, "_freeda_app_python", lambda: None)
    monkeypatch.delenv(rn.ENV_DESKTOP, raising=False)
    calls = []
    monkeypatch.setattr(
        subprocess, "run",
        lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0))

    rn.desktop_notify({"label": "x"})

    assert len(calls) == 1 and calls[0][0][0] == "osascript"


def test_desktop_notify_falls_back_when_the_helper_fails(monkeypatch, tmp_path):
    import subprocess

    fake_python = tmp_path / "Python"
    fake_python.write_text("")
    helper = tmp_path / "notify_helper.py"
    helper.write_text("")
    monkeypatch.setattr(rn, "_freeda_app_python", lambda: fake_python)
    monkeypatch.setattr(rn, "_NOTIFY_HELPER", helper)
    monkeypatch.delenv(rn.ENV_DESKTOP, raising=False)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 2 if argv[0] == str(fake_python) else 0)

    monkeypatch.setattr(subprocess, "run", fake_run)

    rn.desktop_notify({"label": "x"})

    assert len(calls) == 2 and calls[1][0] == "osascript"


def test_freeda_app_python_is_none_without_a_bundle(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert rn._freeda_app_python() is None


def test_banner_prefers_the_bundle_that_carries_freeda_portrait(monkeypatch, tmp_path):
    """``Freeda.app`` (``ai.freeda.mini``) shows the portrait, so it wins.

    ``Freeda Mini.app`` carries the same portrait; the Terminal and Workspace
    bundles deliver too, but their banners wear the terminal or workspace icon.
    The order is fixed, not first-found, so a machine with every bundle installed
    still posts Freeda's face.
    """
    root = tmp_path / "Library" / "Application Support" / "Freeda"
    for name in ("Freeda Terminal.app", "Freeda Mini.app", "Freeda.app",
                 "Freeda Workspace.app"):
        exe = root / name / "Contents" / "MacOS" / "Python"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("")
    monkeypatch.setenv("HOME", str(tmp_path))

    chosen = rn._freeda_app_python()

    assert chosen is not None
    assert chosen.parts[-4] == "Freeda.app"
    assert rn._NOTIFIER_BUNDLES[0] == "Freeda.app"


def test_mini_bundle_also_wears_the_portrait(monkeypatch, tmp_path):
    """A machine with only ``Freeda Mini.app`` still posts Freeda's face.

    Mini is Freeda's small surface; it shares the ``ai.freeda.mini`` identity and
    portrait with ``Freeda.app`` (main), so it must sit before the Terminal
    bundle, never after it.
    """
    root = tmp_path / "Library" / "Application Support" / "Freeda"
    for name in ("Freeda Mini.app", "Freeda Terminal.app"):
        exe = root / name / "Contents" / "MacOS" / "Python"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("")
    monkeypatch.setenv("HOME", str(tmp_path))

    chosen = rn._freeda_app_python()

    assert chosen is not None
    assert chosen.parts[-4] == "Freeda Mini.app"
    assert (rn._NOTIFIER_BUNDLES.index("Freeda Mini.app")
            < rn._NOTIFIER_BUNDLES.index("Freeda Terminal.app"))


def test_notify_helper_rejects_missing_arguments():
    from freeda_app.workers import notify_helper

    assert notify_helper.main(["notify_helper.py"]) == 2


# ---------------------------------------------------------------------------
# The Messages reader path (forwarded SMS)
# ---------------------------------------------------------------------------
def _row(reference: str, when: str) -> dict:
    return {"reference": reference, "type": "received", "amount": "100.00",
            "counterparty": "X", "transaction_time": when}


def test_transaction_notices_banner_fresh_and_quietly_skip_backlog(monkeypatch, tmp_path):
    monkeypatch.setenv(rn.ENV_STATE, str(tmp_path / "n.json"))
    now = datetime.now(timezone.utc)
    rows = {
        "fresh1": _row("fresh1", now.isoformat()),
        "old1": _row("old1", (now - timedelta(hours=5)).isoformat()),
    }
    monkeypatch.setattr(mpesa_store, "notice_for_reference", lambda ref: rows.get(ref))

    fresh = rn.transaction_notices(["fresh1", "old1"])
    assert [n["key"] for n in fresh] == ["banking:fresh1"]
    # Both are remembered now: the stale one stays quiet, the fresh one is not repeated.
    assert rn.transaction_notices(["fresh1", "old1"]) == []
    assert rn.transaction_notices(["missing"]) == []


def test_transaction_notices_dedupe_across_calls(monkeypatch, tmp_path):
    monkeypatch.setenv(rn.ENV_STATE, str(tmp_path / "n.json"))
    row = _row("R9", datetime.now(timezone.utc).isoformat())
    monkeypatch.setattr(mpesa_store, "notice_for_reference", lambda ref: row)

    assert len(rn.transaction_notices(["R9"])) == 1
    assert rn.transaction_notices(["R9"]) == []


# ---------------------------------------------------------------------------
# The gateway hook
# ---------------------------------------------------------------------------
def _sign(token, body):
    stamp = str(int(time.time()))
    sig = hmac.new(token.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return stamp, sig


def test_gateway_notifies_once_for_a_new_transaction(monkeypatch, tmp_path):
    monkeypatch.setattr(mpesa_store, "DB_PATH", tmp_path / "mpesa.sqlite3")
    token = "x" * 32
    seen = []
    app = mpesa_gateway.create_app(token, on_ingest=lambda row: seen.append(row))
    payload = json.dumps({
        "sender": "MPESA",
        "body": ("UKP2530ANF Confirmed. Ksh525.00 sent to LOKONE 0711850726 on 25/11/26 "
                 "at 9:50 PM. New M-PESA balance is Ksh115.74."),
    }).encode()

    async def scenario():
        async with TestClient(TestServer(app)) as client:
            stamp, sig = _sign(token, payload)
            first = await client.post("/api/mpesa/sms", data=payload, headers={
                "X-Freeda-Timestamp": stamp, "X-Freeda-Signature": sig})
            assert first.status == 200 and (await first.json())["accepted"] is True
            stamp, sig = _sign(token, payload)
            second = await client.post("/api/mpesa/sms", data=payload, headers={
                "X-Freeda-Timestamp": stamp, "X-Freeda-Signature": sig})
            assert second.status == 200 and (await second.json())["duplicate"] is True

    asyncio.run(scenario())
    assert len(seen) == 1                       # the duplicate did not re-notify
    assert seen[0]["amount"] == "525.00"
    assert seen[0]["counterparty"] == "LOKONE"
    assert seen[0]["reference"]
