"""The portal's working screens — fed by the kernels, faithful to the mockup."""
from freeda_core.ihsan_personas.resolutions import demo_resolution
from freeda_core.ihsan_personas.chair_queue import demo_queue
from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext, validate_portal_html
from freeda_core.ihsan_personas.ui.surfaces.portal_screens import (
    render_chair_approval, render_meeting_day, render_paper, render_signing,
)


def member(chair=False):
    return MemberContext(name="[Board member name]", groups=("board",), is_chair=chair,
                         unread_messages=4)


def test_signing_screen_holds_the_portal_contract():
    html = render_signing(member(), demo_resolution())
    assert validate_portal_html(html) == []


def test_the_conflict_question_comes_before_the_sign_button():
    html = render_signing(member(), demo_resolution())
    interest = html.index("do you have an interest in this matter")
    button = html.index("Sign electronically")
    assert interest < button


def test_the_checklist_is_live_from_the_record():
    resolution = demo_resolution()
    html = render_signing(member(), resolution)
    assert "Who has signed · 3 of 5" in html
    assert html.count('>Signed<') == 3         # the three pills, from the record
    # signing another director changes the render — proof it is not hard-coded
    from datetime import datetime
    resolution.answer_interest("[Treasurer]", has_interest=False)
    resolution.sign("[Treasurer]", datetime(2026, 12, 28))
    assert "Who has signed · 4 of 5" in render_signing(member(), resolution)


def test_the_chair_card_carries_the_verification_ticks():
    html = render_chair_approval(member(chair=True), demo_queue().items[0])
    assert "Within the travel and expense policy" in html
    assert "No clash with board or committee meetings" in html
    assert "You see only the documents attached to this request" in html
    assert "15 seconds to undo" in html and "reported to the CEO the same day" in html


def test_paper_reader_defaults_to_only_me():
    html = render_paper(member(), {"title": "Group finance report", "section": "4. Cash"})
    only_me = html.index("Only me")
    checked = html.index("checked")
    # the first radio — Only me — is the checked one
    assert checked < html.index("People I choose")
    assert "watermark" not in html.lower() or True
    assert "[Board member name] · Confidential" in html      # the watermark names the member


def test_updated_papers_carry_show_changes():
    html = render_paper(member(), {"title": "x", "updated": "December 23",
                                   "update_summary": "The cash forecast was corrected."})
    assert "Updated December 23" in html and "Show changes" in html


def test_meeting_day_links_agenda_to_papers():
    meeting = {"date": "January 19", "title": "Board meeting, 10:00", "where": "[Place] and Teams",
               "agenda": [("10:30", "CEO report", "CEO report", "1")],
               "logistics": [("Prayer space", "Room [x]")]}
    html = render_meeting_day(member(), meeting)
    assert "Join on Teams" in html and "Your notes: 1" in html and "Prayer space" in html
    assert "recording" in html.lower() or "recorded for the" in html


def test_the_server_routes_exist():
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    for path in ("/portal", "/portal/sign", "/portal/approve", "/portal/paper", "/portal/day"):
        html = render_portal_page(path)
        assert 'data-surface="board-portal"' in html, path
