"""The settings surface — one page, seven sections, permission visible.

The design is exact about what a setting row is: its name, one line on what
it does, the current value, who can change it, and a Change button. The
no-repeats rule renders as links, never as duplicated controls — booking
rules are edited on the Calendar page or nowhere.
"""
from __future__ import annotations

from html import escape

from ...settings import CEO_ALONE, CEO_AND_ADESO_IT, SECTIONS, SettingsStore

PERMISSION_WORDS = {
    CEO_ALONE: "You alone",
    CEO_AND_ADESO_IT: "You and Adeso IT together",
}

# the no-repeats links — settings that live on their own pages
LINKS_ELSEWHERE = (
    ("Focus time, booking rules and away dates", "/calendar"),
    ("Board portal access and security", "/portal/members"),
)


def render_settings(store: SettingsStore) -> str:
    parts = ['<main class="settings-page">',
             "<h1>Settings</h1>",
             '<p class="what-is-this">Everything you can change without code, in one place, '
             "with who can change each setting. Every change is recorded in the Activity log.</p>",
             '<search><input type="search" placeholder="Search settings" data-search="true"></search>',
             '<nav class="section-list">']
    for section in SECTIONS:
        parts.append(f'<a href="#{escape(section.lower().replace(" ", "-"))}">{escape(section)}</a>')
    parts.append("</nav>")
    for number, section in enumerate(SECTIONS, start=1):
        parts.append(f'<section class="settings-section" id="{escape(section.lower().replace(" ", "-"))}">'
                     f"<h2>{number}. {escape(section)}</h2>")
        rows = [s for s in store.settings.values() if s.section == section]
        for setting in rows:
            who = PERMISSION_WORDS[setting.permission]
            value = escape(str(setting.value))
            # the design names settings in words — the key is its slug form
            display = setting.key.replace("-", " ").capitalize()
            parts.append(
                f'<div class="setting-row" data-key="{escape(setting.key)}">'
                f"<strong>{escape(display)}</strong>"
                f'<p class="what-it-does">{escape(setting.what_it_does)}</p>'
                f'<span class="current-value">{value}</span>'
                f'<span class="who-can-change">{escape(who)}</span>')
            if setting.locked:
                parts.append(f'<span class="locked">Locked — {escape(setting.lock_reason)}</span>')
            else:
                parts.append(f'<button data-action="change-setting" data-setting="{escape(setting.key)}">Change</button>')
            parts.append("</div>")
        parts.append("</section>")
    parts.append('<section class="lives-elsewhere"><h2>On their own pages</h2>')
    for label, target in LINKS_ELSEWHERE:
        parts.append(f'<a class="elsewhere-link" href="{escape(target)}">{escape(label)}</a>')
    parts.append("</section>")
    parts.append('<section class="settings-changes"><h2>Activity log</h2>'
                 '<p class="mu">Settings changes recorded in this session.</p>')
    if store.change_log:
        for line in store.change_log:
            parts.append(f'<div class="setting-row"><strong>{escape(str(line["setting"]))}</strong>'
                         f'<span class="current-value">{escape(str(line["before"]))} &#8594; '
                         f'{escape(str(line["after"]))}</span>'
                         f'<span class="who-can-change">{escape(str(line["by"]))}</span></div>')
    else:
        parts.append('<p class="mu">No changes yet.</p>')
    parts.append("</section></main>")
    return "\n".join(parts)


def validate_settings_html(html: str) -> list[str]:
    errors = []
    for section in SECTIONS:
        if escape_section(section) not in html:
            errors.append(f"missing section: {section}")
    if html.count('type="search"') != 1:
        errors.append("exactly one settings search box")
    for repeated in ("booking-rules", "portal-access"):
        if f'data-setting="{repeated}"' in html:
            errors.append(f"'{repeated}' must be a link, never a control — the no-repeats rule")
    if "who-can-change" not in html:
        errors.append("every setting shows who can change it")
    return errors


def escape_section(section: str) -> str:
    return section.lower().replace(" ", "-")
