"""W13: the settings permission model and the no-repeats rule."""
import pytest
from freeda_core.ihsan_personas.settings import (
    CEO_AND_ADESO_IT, Setting, SettingsError, SettingsStore, current_values,
)


def store():
    s = SettingsStore()
    for setting in current_values():
        s.add(setting)
    return s


def test_the_current_values_cover_the_spec_table():
    keys = {s.key for s in current_values()}
    assert {"daily-briefing", "time-zone", "quiet-hours", "ask-me-first",
            "undo-window", "late-items-move-up", "follow-up-chase", "meeting-requests"} <= keys


def test_ceo_alone_settings_change_only_by_her():
    s = store()
    with pytest.raises(SettingsError, match="CEO alone"):
        s.change("daily-briefing", "8:00", by_ceo=False, by_adeso_it=True)
    line = s.change("daily-briefing", "8:00", by_ceo=True, by_adeso_it=False)
    assert line["before"] == "9:00 a.m., where the CEO is"
    assert line["after"] == "8:00"


def test_important_settings_need_both():
    s = store()
    with pytest.raises(SettingsError, match="together"):
        s.change("late-items-move-up", "never", by_ceo=True, by_adeso_it=False)
    with pytest.raises(SettingsError, match="together"):
        s.change("late-items-move-up", "never", by_ceo=False, by_adeso_it=True)
    s.change("late-items-move-up", "never", by_ceo=True, by_adeso_it=True)
    assert s.settings["late-items-move-up"].value == "never"


def test_locked_settings_do_not_change():
    s = store()
    with pytest.raises(SettingsError, match="locked until the authorisation matrix"):
        s.change("ask-me-first", "nothing", by_ceo=True, by_adeso_it=True)


def test_the_no_repeats_rule_is_structural():
    with pytest.raises(SettingsError, match="never repeats"):
        Setting("booking-rules", "Your day", "x", "6 meetings", "ceo-alone").validate()
    with pytest.raises(SettingsError, match="never repeats"):
        Setting("portal-access", "Board portal", "x", "on", "ceo-and-adeso-it").validate()


def test_unknown_sections_and_permissions_raise():
    with pytest.raises(SettingsError, match="seven sections"):
        Setting("x", "Misc", "x", 1, "ceo-alone").validate()
    with pytest.raises(SettingsError):
        Setting("y", "Your day", "x", 1, "anyone").validate()


def test_every_change_lands_in_the_log():
    s = store()
    s.change("undo-window", 20, by_ceo=True, by_adeso_it=False)
    s.change("daily-briefing", "8:30", by_ceo=True, by_adeso_it=False)
    assert len(s.change_log) == 2
    assert s.change_log[0]["before"] == 15 and s.change_log[0]["after"] == 20
