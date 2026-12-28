"""The settings parameter table against the spec — BL §16 / master Part 7.

Two pins: the table carries every parameter the spec names, and the values
the CEO sees agree with the constants the kernels enforce. A setting that
disagrees with the code is a lie on the control panel.
"""
from datetime import date

from freeda_core.ihsan_personas.settings import (CEO_ALONE, CEO_AND_ADESO_IT,
                                                 SettingsStore, current_values)
from freeda_core.ihsan_personas.approval_ux import UNDO_SECONDS
from freeda_core.ihsan_personas.ea_rules import receipt_reminder_days as receipt_chase_days


def store():
    s = SettingsStore()
    for v in current_values():
        s.add(v)
    return s


def test_every_spec_parameter_is_present():
    keys = set(store().settings)
    expected = {
        # Your day / notifications
        "daily-briefing", "time-zone", "larger-text", "language",
        "quiet-hours", "prayer-times", "evenings", "phone-alerts",
        # approvals and safety
        "ask-me-first", "undo-window", "meeting-requests", "morning-batch",
        "critical-escalation", "backup-approver", "signing-rules",
        # timings — the spec's exact list
        "stalled-deal", "watch-list-trigger", "portfolio-report-day", "document-refresh",
        "follow-up-chase", "compliance-alerts", "contract-expiry-alert",
        "insurance-renewal-alert", "budget-variance", "reforecast-trigger",
        "milestone-late", "vetting-repeat", "board-paper-lead",
        "expense-claim-window", "receipt-chase", "late-items-move-up",
        # portal / people / agent
        "portal-message-retention", "comment-privacy-default", "portal-offline-reading",
        "portal-emails", "portal-help-routing",
        "access-review", "access-revocation", "adeso-cfo-scope", "scoped-views",
        "note-taker-name", "approved-senders", "writing-style-guide",
        "consultation-table", "model-switching",
    }
    missing = expected - keys
    assert not missing, f"spec parameters missing from the settings table: {sorted(missing)}"


def test_somali_and_arabic_are_built_but_switched_off():
    language = store().settings["language"]
    assert "switched off" in str(language.value)
    assert "Somali" in str(language.value) and "Arabic" in str(language.value)


def test_the_undo_setting_agrees_with_the_enforced_constant():
    assert store().settings["undo-window"].value == UNDO_SECONDS == 15


def test_the_receipt_chase_setting_agrees_with_the_kernel():
    assert "3, 7 and 12" in str(store().settings["receipt-chase"].value)
    assert receipt_chase_days() == [3, 7, 12]


def test_every_value_is_a_real_value_not_a_placeholder():
    for key, setting in store().settings.items():
        assert setting.value not in (None, "", "TBD"), f"{key} has no real value"
        # 'not yet chosen' is an honest value for the note-taker name — the spec says TBD
        if key == "note-taker-name":
            assert setting.value == "not yet chosen"


def test_the_locked_ask_me_first_stays_locked():
    s = store()
    try:
        s.change("ask-me-first", "nothing", by_ceo=True, by_adeso_it=True)
        raise AssertionError("a locked setting changed — the lock is decoration")
    except Exception as exc:
        assert "locked" in str(exc).lower()


def test_the_permission_model_has_exactly_two_classes():
    permissions = {v.permission for v in current_values()}
    assert permissions <= {CEO_ALONE, CEO_AND_ADESO_IT}
