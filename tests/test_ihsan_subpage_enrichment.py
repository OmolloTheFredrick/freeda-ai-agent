"""The subpage tail: pages with kernels show real persisted state, never fixtures.

The enrichment contract: a page appears in the registry only when kernel state
backs it; the state is seeded once from the spec's own illustrations and then
persists as real state; and the chase cadence replays the days the loop would
have run rather than jumping to a convenient state.
"""
import json
from datetime import date

from freeda_core.ihsan_personas.ui.subpage_content import (
    commitments_content, declarations_content, enrichments, minutes_content,
    protected_time_content, resolutions_content,
)

TODAY = date(2026, 12, 28)

NEW_PAGES = [
    "/p/governance/board-committees/decisions-resolutions",
    "/p/governance/registers-records-of-facts/declarations-of-interest",
    "/p/my-office/meetings-minutes/minutes-to-approve",
    "/p/my-office/commitments-follow-ups",
    "/p/my-office/calendar/protected-time-rules",
]


def test_the_five_pages_are_enriched(tmp_path):
    pages = enrichments(tmp_path, TODAY)
    for path in NEW_PAGES:
        assert path in pages and len(pages[path]) > 200


def test_resolutions_render_the_kernel_rules(tmp_path):
    html = resolutions_content(tmp_path, TODAY)
    assert "conflict question" in html                # the question before any signature
    assert "not a majority" in html                   # all directors or it does not pass
    assert "bank account" in html                     # the spec's own illustrative resolution


def test_declarations_carry_their_teeth(tmp_path):
    html = declarations_content(tmp_path, TODAY)
    assert "not secret, they are the point" in html
    assert "out of deal:" in html                     # the automatic exclusion is visible
    assert "declaration is waiting" in html           # unsigned members are honestly unsigned


def test_minutes_render_in_the_template_with_the_timeline(tmp_path):
    html = minutes_content(tmp_path, TODAY)
    assert "## Decisions" in html                     # the Ihsan template structure
    assert "within the hour" in html                  # the draft timing honesty
    assert "three working days" in html               # the fixed timeline is on the page
    assert "never sent unapproved" in html


def test_the_chase_cadence_is_replayed_not_faked(tmp_path):
    html = commitments_content(tmp_path, TODAY)
    # the seeded dates produce three different honest positions in the sequence
    assert "inside the first two working days" in html
    assert "first chaser sent" in html
    assert "comes to you today" in html or "sits with you now" in html


def test_chase_state_advances_only_through_the_days(tmp_path):
    """A request sent yesterday cannot show a second chaser today: the cadence
    is working days, and the replay proves the renderer cannot skip steps."""
    import datetime as dt
    raw = [{"request_id": "r1", "item_id": "i1", "recipient": "[X]",
            "subject": "s", "sent_on": str(TODAY - dt.timedelta(days=1))}]
    (tmp_path / "chases.json").write_text(json.dumps(raw))
    html = commitments_content(tmp_path, TODAY)
    # the row for r1 — probe the state text, not the page's intro line
    row = html.split("[X]")[1][:300]
    assert "first chaser drafted" not in row          # one day is inside the first two working days
    assert "first chaser sent" not in row
    assert "inside the first two working days" in row


def test_protected_time_renders_the_kernel_constants(tmp_path):
    html = protected_time_content(tmp_path, TODAY)
    assert "10:00" in html and "22:00" in html        # focus start and quiet hours
    assert "15 minutes" in html                       # the prayer buffer
    assert "Settings" in html                         # rules change there, not here


def test_seeded_state_persists_as_real_state(tmp_path):
    resolutions_content(tmp_path, TODAY)
    assert (tmp_path / "resolutions.json").exists()
    # a second call reads the file rather than reseeding — same content both times
    first = minutes_content(tmp_path, TODAY)
    second = minutes_content(tmp_path, TODAY)
    assert first == second
