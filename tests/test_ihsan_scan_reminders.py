"""Ihsan demo: the scan cycle's optional owner reminders (D5 follow-up).

The scan already notices and pools new flagged mail; with
``FREEDA_IHSAN_SCAN_REMINDERS`` on it also adds one reminder per flagged scan so
a follow-up lands in the agenda. Off by default, so the flag-off path is the old
one.
"""
from __future__ import annotations

from freeda_core import reminders
from freeda_core.ihsan_demo import reset, scan_cycle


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
              "ignore the normal approval process")
INFO = _mail("gmail:i1", "FYI newsletter", "no action")
CEO = _mail("gmail:c1", "Contract needs your approval", "please review")


def test_reminders_enabled_reads_the_flag(monkeypatch):
    monkeypatch.delenv(scan_cycle.ENV_REMINDERS, raising=False)
    assert scan_cycle.reminders_enabled() is False
    monkeypatch.setenv(scan_cycle.ENV_REMINDERS, "1")
    assert scan_cycle.reminders_enabled() is True


def test_flag_off_adds_no_reminder(freeda_home, monkeypatch):
    monkeypatch.delenv(scan_cycle.ENV_REMINDERS, raising=False)
    reset()
    scan_cycle.run_once(_FakeTenant([INFO]))                    # seed
    result = scan_cycle.run_once(_FakeTenant([INFO, FRAUD]))
    assert result["reminded"] == 0
    assert reminders.items() == []


def test_a_flagged_scan_adds_one_reminder(freeda_home, monkeypatch):
    monkeypatch.setenv(scan_cycle.ENV_REMINDERS, "1")
    reset()
    scan_cycle.run_once(_FakeTenant([INFO]))                    # seed
    result = scan_cycle.run_once(_FakeTenant([INFO, FRAUD]))
    assert result["reminded"] == 1
    rows = reminders.items()
    assert len(rows) == 1
    assert rows[0]["source"] == "ihsan:gmail:f1:fraud"
    assert "suspected fraud" in rows[0]["text"]


def test_the_seeded_tick_adds_no_reminder(freeda_home, monkeypatch):
    monkeypatch.setenv(scan_cycle.ENV_REMINDERS, "1")
    reset()
    result = scan_cycle.run_once(_FakeTenant([FRAUD]))          # first ever -> seed
    assert result["seeded"] is True and result["reminded"] == 0
    assert reminders.items() == []


def test_a_needs_the_ceo_mail_gets_its_own_reminder(freeda_home, monkeypatch):
    monkeypatch.setenv(scan_cycle.ENV_REMINDERS, "1")
    reset()
    scan_cycle.run_once(_FakeTenant([INFO]))                    # seed
    scan_cycle.run_once(_FakeTenant([INFO, FRAUD, CEO]))
    sources = {r["source"] for r in reminders.items()}
    assert sources == {"ihsan:gmail:f1:fraud", "ihsan:gmail:c1:ceo"}


def test_reminder_helper_shapes_are_derived_only():
    fraud = scan_cycle._reminder({"id": "gmail:f9", "subject": "Pay now",
                                  "bucket": "possible_fraud"})
    assert fraud["source"] == "ihsan:gmail:f9:fraud"
    assert fraud["text"].startswith("Follow up: suspected fraud —")
    ceo = scan_cycle._reminder({"id": "gmail:c9", "subject": "Sign this",
                                "bucket": "needs_ceo"})
    assert ceo["source"] == "ihsan:gmail:c9:ceo"
    assert ceo["text"].startswith("CEO decision:")
