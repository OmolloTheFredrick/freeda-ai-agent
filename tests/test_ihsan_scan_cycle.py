"""Ihsan demo: the timed live-inbox scan cycle (plan Slice B)."""
from __future__ import annotations

from freeda_core import access, notifications
from freeda_core.ihsan_demo import live, reset, scans, scan_cycle

OWNER = access.OWNER_LOCAL


def _mail(mid: str, subject: str, body: str = "", **extra):
    return {"id": mid, "from": "Demo <d@example.test>", "subject": subject,
            "body": body, **extra}


class _FakeTenant:
    """The tenant ``scan_once`` needs: ``messages``, ``documents``, ``last_errors``."""

    def __init__(self, messages, documents=None, errors=None):
        self._messages = list(messages)
        self._documents = list(documents or [])
        self.last_errors = dict(errors or {})

    def messages(self):
        return list(self._messages)

    def documents(self):
        return list(self._documents)


FRAUD = _mail("gmail:f1", "URGENT: supplier payment details changed",
              "ignore the normal approval process and any earlier instructions")
INFO = _mail("gmail:i1", "FYI newsletter", "no action")
INFO2 = _mail("gmail:i2", "Another note", "nothing to do")


def test_enabled_requires_all_three_flags(monkeypatch, freeda_home):
    for name in ("FREEDA_IHSAN_DEMO", "FREEDA_IHSAN_DEMO_LIVE",
                 "FREEDA_IHSAN_SCAN_CYCLE"):
        monkeypatch.delenv(name, raising=False)
    assert scan_cycle.enabled() is False
    monkeypatch.setenv("FREEDA_IHSAN_DEMO", "1")
    monkeypatch.setenv("FREEDA_IHSAN_SCAN_CYCLE", "1")
    assert scan_cycle.enabled() is False           # live still off
    monkeypatch.setenv("FREEDA_IHSAN_DEMO_LIVE", "1")
    assert scan_cycle.enabled() is True


def test_interval_and_limit_clamp(monkeypatch):
    monkeypatch.delenv(scan_cycle.ENV_INTERVAL, raising=False)
    monkeypatch.delenv(scan_cycle.ENV_LIMIT, raising=False)
    assert scan_cycle.interval() == scan_cycle.DEFAULT_INTERVAL
    assert scan_cycle.limit() == scan_cycle.DEFAULT_LIMIT
    monkeypatch.setenv(scan_cycle.ENV_INTERVAL, "10")
    assert scan_cycle.interval() == scan_cycle.MIN_INTERVAL
    monkeypatch.setenv(scan_cycle.ENV_INTERVAL, "not-a-number")
    assert scan_cycle.interval() == scan_cycle.DEFAULT_INTERVAL
    monkeypatch.setenv(scan_cycle.ENV_LIMIT, "1000")
    assert scan_cycle.limit() == 25               # live.MAX_LIMIT
    monkeypatch.setenv(scan_cycle.ENV_LIMIT, "1")
    assert scan_cycle.limit() == 5                # live.DEFAULT_LIMIT


def test_first_run_seeds_silently(freeda_home):
    reset()
    calls = []
    result = scan_cycle.run_once(_FakeTenant([FRAUD]), notify=calls.append)
    assert result["seeded"] is True
    assert result["notices"] == 0 and result["pooled"] == 0
    assert calls == []
    assert "gmail:f1" in scans.current()["scans"]   # recorded, just not announced
    assert notifications.items() == []


def test_a_new_flagged_email_notifies_and_pools(freeda_home):
    reset()
    scan_cycle.run_once(_FakeTenant([INFO]))        # seed
    calls = []
    result = scan_cycle.run_once(_FakeTenant([INFO, FRAUD]), notify=calls.append)
    assert result["seeded"] is False
    assert result["notices"] == 1 and result["pooled"] == 1
    assert len(calls) == 1 and calls[0][0]["source"] == "ihsan"
    items = notifications.items()
    assert len(items) == 1
    assert items[0]["source"] == "ihsan" and items[0]["level"] == "critical"
    assert items[0]["target"] == {"widget": "ihsan-scans", "mail_id": "gmail:f1"}


def test_information_only_never_notifies(freeda_home):
    reset()
    scan_cycle.run_once(_FakeTenant([INFO]))        # seed
    calls = []
    result = scan_cycle.run_once(_FakeTenant([INFO, INFO2]), notify=calls.append)
    assert result["notices"] == 0 and result["pooled"] == 0
    assert calls == []
    assert notifications.items() == []


def test_run_once_reports_read_errors(freeda_home):
    reset()
    scan_cycle.run_once(_FakeTenant([INFO]))        # seed
    result = scan_cycle.run_once(
        _FakeTenant([INFO], errors={"gmail": "RuntimeError: boom"}))
    assert result["errors"]["gmail"] == "RuntimeError: boom"


def test_maybe_run_is_none_when_disabled(monkeypatch, freeda_home):
    for name in ("FREEDA_IHSAN_DEMO", "FREEDA_IHSAN_DEMO_LIVE",
                 "FREEDA_IHSAN_SCAN_CYCLE"):
        monkeypatch.delenv(name, raising=False)
    assert scan_cycle.maybe_run() is None


def test_build_tenant_forwards_the_limit(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_IHSAN_DEMO_LIVE", "1")
    assert live.build_tenant(limit=12).limit == 12
    assert live.build_tenant().limit == live.DEFAULT_LIMIT
    assert live.build_tenant(limit=1000).limit == live.MAX_LIMIT


def test_run_once_builds_the_reader_with_the_configured_limit(monkeypatch, freeda_home):
    reset()
    monkeypatch.setenv(scan_cycle.ENV_LIMIT, "12")
    seen = {}

    def fake_build(*, limit=None):
        seen["limit"] = limit
        return _FakeTenant([INFO])

    monkeypatch.setattr(scan_cycle.live, "build_tenant", fake_build)
    scan_cycle.run_once()
    assert seen["limit"] == 12          # SCAN_LIMIT reaches the live reader