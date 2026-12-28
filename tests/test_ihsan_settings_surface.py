"""The settings surface: seven sections, permissions visible, no repeats."""
from freeda_core.ihsan_personas.settings import (CEO_ALONE, CEO_AND_ADESO_IT, Setting,
                                                  SettingsStore)
from freeda_core.ihsan_personas.ui.surfaces.settings import render_settings, validate_settings_html


def store():
    s = SettingsStore()
    s.add(Setting(key="briefing-time", section="Your day", what_it_does="When the morning briefing arrives",
                  value="09:00", permission=CEO_ALONE))
    s.add(Setting(key="undo-window", section="Approvals and safety", what_it_does="Seconds to undo a send",
                  value=15, permission=CEO_AND_ADESO_IT))
    s.add(Setting(key="ask-me-first", section="Approvals and safety",
                  what_it_does="Everything to another person needs approval", value=True,
                  permission=CEO_AND_ADESO_IT, locked=True,
                  lock_reason="until the authorisation matrix is approved"))
    return s


def test_seven_sections_all_render():
    html = render_settings(store())
    assert validate_settings_html(html) == []
    for section in ("Your day", "Notifications and quiet hours", "Approvals and safety",
                    "Timings and reminders", "Board portal", "People and access", "The agent"):
        assert section in html


def test_each_row_carries_the_four_facts():
    html = render_settings(store())
    assert "When the morning briefing arrives" in html        # what it does
    assert "09:00" in html                                    # current value
    assert "You alone" in html                                # who can change it
    assert 'data-action="change-setting"' in html             # the change button


def test_permission_wording_is_exact():
    html = render_settings(store())
    assert "You and Adeso IT together" in html


def test_locked_settings_show_the_reason_not_the_button():
    html = render_settings(store())
    assert "until the authorisation matrix is approved" in html
    row_start = html.index("ask-me-first")
    row_end = html.index("</div>", row_start)
    assert "change-setting" not in html[row_start:row_end]     # no Change button on a locked row


def test_no_repeats_render_as_links():
    html = render_settings(store())
    assert 'href="/calendar"' in html       # a real route — the link goes somewhere
    assert "data-open" not in html              # never a dead indirection
    assert 'data-setting="booking-rules"' not in html
