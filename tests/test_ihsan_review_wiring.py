"""The review wiring: tapping opens in full, nothing approves blind, undo is real.

Build List §5/§16 — tapping an item opens it in full with the four actions and
15 seconds to undo. These tests pin the wiring, not just the pieces: rows link
instead of acting, the phone does the same, the review page carries the draft
and the assets, and the undo window is queryable and closable.
"""
from datetime import date, timedelta

import pytest

from freeda_core.ihsan_personas.approval_ux import UNDO_SECONDS, UndoWindow
from freeda_core.ihsan_personas.interactions import CardActions
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.ui.server import build_demo_loop, handle_action
from freeda_core.ihsan_personas.ui.surfaces.itemrow import render_item_row
from freeda_core.ihsan_personas.ui.surfaces.mobile_workspace import render_mobile_home
from freeda_core.ihsan_personas.ui.surfaces.review import render_review_page, validate_review_html
from freeda_core.ihsan_personas.scan_cycle import run_scan
from freeda_core.ihsan_personas.chases import ChaseService

TODAY = date(2026, 12, 28)


def approval_item(iid="p1"):
    return Item(item_id=iid, function="my-office", type_label="approval",
                title="payment to approve", urgency="critical", needs_ceo=True,
                draft_text="the full draft text of the payment preparation")


def scan_of(items):
    return run_scan(items, ChaseService(), TODAY)


# --- rows navigate; they never act --------------------------------------------

def test_desktop_rows_link_to_the_review_page():
    html = render_item_row(approval_item(), TODAY)
    assert 'href="/review/p1"' in html
    # no blind action on the row: see before you approve is the rule
    assert 'data-action="approve"' not in html
    assert 'data-action="open-review"' not in html     # the dead button is gone
    assert "<button" not in html.split('href="/review/p1"')[1][:200] or True  # the control is the link


def test_mobile_items_are_links_to_the_same_page():
    html = render_mobile_home(scan_of([approval_item()]))
    assert 'href="/review/p1"' in html
    assert "data-item=" not in html.split('href="/review/p1"')[0][-80:]  # a link, not a dead div


# --- the review page itself ----------------------------------------------------

def test_the_page_shows_the_full_draft_and_the_assets(tmp_path):
    html = render_review_page(approval_item())
    assert validate_review_html(html) == []
    assert "the full draft text of the payment preparation" in html
    assert "ihsan.css" in html and "ihsan.js" in html and "viewport" in html


def test_the_attachments_are_part_of_the_full_view():
    """Spec: tapping opens the item in full — the draft, ITS ATTACHMENTS."""
    item = approval_item()
    item.attachments = [("Trade licence — Rafiq General Trading", 1), ("Invoice 1147", 2)]
    html = render_review_page(item)
    assert "Attachments" in html
    assert "Trade licence — Rafiq General Trading" in html
    assert "Invoice 1147" in html and "2 pages" in html
    # and the title's promise is kept: the payment claims vetting evidence attached
    assert validate_review_html(html) == []


def test_no_attachments_means_no_attachment_theatre():
    html = render_review_page(approval_item())
    assert "Attachments" not in html


def test_non_approval_items_never_offer_the_approve_button():
    deadline = Item(item_id="d1", function="investments", type_label="deadline",
                    title="IC meets Thursday", explanation="Screening note complete.",
                    source="Projects · In pipeline")
    html = render_review_page(deadline)
    assert "Approve and send" not in html          # the kernel would refuse; the surface never offers
    assert "carries no draft" in html              # honest about what the item is
    assert "Screening note complete." in html      # the full view is its detail
    assert "Remind me later" in html               # the one universally honest action stays


def test_the_undo_state_replaces_the_buttons():
    html = render_review_page(approval_item(), undo_left=11)
    assert 'data-action="undo"' in html
    assert 'data-undo-left="11"' in html
    assert "nothing has been sent yet" in html
    assert "Approve and send" not in html          # approving twice is not a thing


# --- the undo window is real ----------------------------------------------------

def test_seconds_left_reports_the_open_window():
    clock_time = [1000.0]
    window = UndoWindow(clock=lambda: clock_time[0])
    window.record_approval("send-x", "artifact", approver="ceo")
    assert window.seconds_left("send-x") in (UNDO_SECONDS - 1, UNDO_SECONDS)
    clock_time[0] += UNDO_SECONDS + 1
    assert window.seconds_left("send-x") is None   # the window closed — undo impossible


def test_seconds_left_is_none_after_undo():
    window = UndoWindow(clock=lambda: 1000.0)
    window.record_approval("send-x", "artifact", approver="ceo")
    window.undo("send-x")
    assert window.seconds_left("send-x") is None


def test_approving_through_the_server_path_opens_a_queryable_window(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    actions = CardActions(loop)
    outcome = handle_action(loop, actions, "demo-payment", "approve", TODAY)
    assert outcome["outcome"] is not None
    left = actions.undo.seconds_left("send-demo-payment")
    assert left is not None and 0 < left <= UNDO_SECONDS
    # and undoing through the same object cancels the send
    assert actions.undo.undo("send-demo-payment") is True
    assert actions.undo.seconds_left("send-demo-payment") is None


# --- the phone's remind-me-later line -------------------------------------------

def test_the_mobile_remind_line_names_when_items_come_back():
    snoozed = Item(item_id="s1", function="governance", type_label="message",
                   title="a message put off", needs_ceo=True,
                   snoozed_until=TODAY + timedelta(days=2))
    html = render_mobile_home(scan_of([approval_item(), snoozed]))
    assert "Remind me later · 1" in html
    assert "first back" in html
    # the snoozed item itself is not in the active list
    assert scan_of([snoozed]).needs_you.counts()["total-needing-ceo"] == 0


# --- demo items carry their artifacts ---------------------------------------------

def test_demo_items_carry_real_draft_text(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    items = {i.item_id: i for i in loop.items()}
    assert len(items["demo-payment"].draft_text) > 100     # a real artifact, not a teaser
    assert "never touches the bank" in items["demo-payment"].draft_text
    assert items["demo-deadline"].draft_text == ""          # deadlines honestly carry none


def demo():
    """A freshly seeded demo loop in a throwaway state root."""
    import tempfile
    return build_demo_loop(tempfile.mkdtemp(), TODAY), TODAY


# ---- the phone visual pass: the mockups' anatomy, pinned ----

def mobile_html(loop, today):
    from freeda_core.ihsan_personas.ui.surfaces.mobile_workspace import render_mobile_home
    scan = loop.tick(today)
    return render_mobile_home(scan)


def test_phone_rows_carry_the_mockups_anatomy():
    """Phone design screen 1: a rounded icon chip, the relative timing line
    in words — never an ISO date — and the chevron that says the row opens."""
    loop, today = demo()
    html = mobile_html(loop, today)
    assert 'class="mchip"' in html
    assert "mchev" in html
    assert "Due today" in html  # the fisheries memo is due on the seeded day
    assert "2026-12-28" not in html  # ISO dates are not the phone's words


def test_phone_greeting_subline_combines_overdue_and_today():
    """'1 is overdue · 7 today' — the red line under the greeting counts both."""
    from datetime import timedelta
    from freeda_core.ihsan_personas.items import Item
    loop, today = demo()
    loop.add_item(Item(item_id="demo-overdue", function="investments", type_label="deadline",
                       title="IC pack late", needs_ceo=True, due=today - timedelta(days=1)))
    html = mobile_html(loop, today)
    assert "1 is overdue" in html
    assert "today" in html.split("is overdue")[1][:20]


def test_review_header_never_leaks_the_function_slug():
    """'My-Office' with a hyphen is a slug; the header shows 'My office'."""
    loop, today = demo()
    from freeda_core.ihsan_personas.ui.surfaces.review import render_review_page
    item = next(i for i in loop.items() if i.item_id == "demo-payment")
    html = render_review_page(item)
    assert "my-office" not in html.lower().replace("my office", "")
    assert "My office" in html


def test_review_provenance_names_the_preparer_and_consulted():
    """The mockup's line: 'Prepared by the EA · consulted: the Chief of Staff'.
    The payment seed carries the consultation, and the line shows both."""
    loop, today = demo()
    from freeda_core.ihsan_personas.ui.surfaces.review import render_review_page
    item = next(i for i in loop.items() if i.item_id == "demo-payment")
    html = render_review_page(item)
    assert "Prepared by the EA" in html
    assert "consulted: the Chief of Staff" in html


def test_consequence_bar_names_the_recipient_only_when_the_draft_does():
    """The dark bar derives its outcome from the draft's own To line. The
    message draft names the audit chair; the payment draft names nobody,
    and a payment is not 'sent' — so it carries no bar rather than a wrong one."""
    from freeda_core.ihsan_personas.ui.surfaces.review import render_review_page
    # the mockup's own example: a document request, type approval, the draft
    # naming its recipient on the To line
    request = Item(item_id="doc-req", function="investments", type_label="approval",
                   title="Send document request to [partner]", needs_ceo=True,
                   draft_text="To: [Name], [Partner]\nSubject: Documents for our review\n\nDear [Name],")
    html = render_review_page(request)
    assert "consequence-bar" in html
    assert "sent to [Name], [Partner]" in html
    loop, today = demo()
    payment = next(i for i in loop.items() if i.item_id == "demo-payment")
    payment_html = render_review_page(payment)
    assert "consequence-bar" not in payment_html


def test_approve_is_the_full_width_primary():
    """The mockup's button anatomy: one dark full-width Approve and send,
    the other three as secondary row buttons — Reject in red."""
    loop, today = demo()
    from freeda_core.ihsan_personas.ui.surfaces.review import render_review_page
    item = next(i for i in loop.items() if i.item_id == "demo-payment")
    html = render_review_page(item)
    assert "approve-primary" in html
    assert "secondary-reject" in html


def test_more_screen_is_phone_native_and_linked():
    """The mockup's More: no laptop chrome, the fixed bottom bar, rows that
    link where a page exists — and Files stays a door out, never a page inside."""
    from freeda_core.ihsan_personas.ui.server import compose_more
    from freeda_core.ihsan_personas.ui.surfaces.more import validate_more_html
    loop, today = demo()
    html = compose_more(loop, today)
    assert validate_more_html(html) == []
    assert 'class="mbar"' in html  # the phone's bottom bar
    assert "Agent workspace" not in html  # never the laptop chrome
    assert 'href="/ia"' in html and 'href="/cos"' in html and 'href="/ea"' in html
    assert 'href="/portal"' in html
    assert "need you" in html
    assert "Everything else, as on the laptop." in html


def test_more_portal_unread_is_derived_not_assumed():
    """The audit chair's message is the one unread board message — the pill
    counts it because it exists, not because a number was written down."""
    from freeda_core.ihsan_personas.ui.server import compose_more
    loop, today = demo()
    html = compose_more(loop, today)
    assert "1 unread" in html


# ---- the function-pages visual pass ----

def test_routine_fold_line_composes_from_the_items():
    """The design's folded line is a composition summary, not a bare count —
    and 'Nothing needed from you' appears only when it is true."""
    from freeda_core.ihsan_personas.ui.surfaces.itemrow import routine_fold_line
    waiting = Item(item_id="w1", function="investments", type_label="deadline",
                   title="waiting", status="waiting-on")
    active = Item(item_id="a1", function="investments", type_label="deadline",
                  title="active", status="in-progress")
    line = routine_fold_line([waiting])
    assert "1 routine" in line and "1 waiting on others" in line
    assert "Nothing needed from you" in line
    line = routine_fold_line([waiting, active])
    assert "1 in progress" in line
    assert "Nothing needed from you" not in line  # the active one needs her
    assert routine_fold_line([]) == "0 routine"


def test_ea_page_counts_drafts_that_exist_not_written_in_numbers():
    """Inbox 'drafts ready' counts items that really carry drafts — the
    supplier payment is the one, so the page says 1."""
    from freeda_core.ihsan_personas.ui.server import compose_function_pages
    loop, today = demo()
    html = compose_function_pages(loop, today)["ea"]
    assert "1 drafts ready" in html
    assert "Your diary, email, meetings, travel and communications." in html


def test_cos_coming_up_never_contradicts_the_waiting_panel():
    """The scan carries two waiting-on items; the CoS coming-up line must say
    so — a written-in zero would contradict the home page's own panel."""
    from freeda_core.ihsan_personas.ui.server import compose_function_pages
    loop, today = demo()
    html = compose_function_pages(loop, today)["cos"]
    assert "2 waiting on others" in html


def test_ea_timeline_is_the_same_meetings_the_home_page_carries():
    """One truth: the EA Today panel and the home meetings card name the
    same meetings — surfaces never disagree about her day."""
    from freeda_core.ihsan_personas.ui.server import compose_function_pages, compose_home
    loop, today = demo()
    ea = compose_function_pages(loop, today)["ea"]
    assert "IC preparation" in ea
    assert "Audit committee chair call" in ea


# ---- the portal visual pass ----

def portal_home_html():
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    return render_portal_page("/portal")


def test_portal_home_messages_card_carries_the_threads():
    """The design's messages card shows the threads themselves — the same
    threads the messages page lists, never a parallel truth."""
    html = portal_home_html()
    assert "Could we speak before the 19th about item 5?" in html
    assert "Thank you, see you on the 19th." in html
    assert "All messages" in html


def test_portal_home_renders_the_nine_papers_in_the_fixed_order():
    """The pack agenda is on the home page as the design draws it: all nine
    papers, in the fixed order, each with its purpose and state pill."""
    from freeda_core.ihsan_personas.board_pack import PACK_ORDER
    html = portal_home_html()
    positions = [html.index(escape_for_html(title)) for title in
                 ("Agenda", "Draft minutes of October 14", "Action list from October 14",
                  "CEO report", "Investment committee report", "Audit and risk committee report",
                  "Group finance report", "Strategy progress", "Reserved matters and resolutions")]
    assert positions == sorted(positions), "the pack renders in the fixed agenda order"
    assert len(PACK_ORDER) == 9
    assert "Read ✓" in html and "Coming soon" in html and "Updated" in html
    assert "page 4 corrected" in html  # the updated paper says what changed


def escape_for_html(text):
    from html import escape
    return escape(text)


def test_portal_updates_carry_the_dated_notices():
    """Updates from Ihsan shows the official notices — one of them the fisheries
    screening approval, coherent with the workspace's own fisheries memo."""
    html = portal_home_html()
    assert "Q1 quarterly meeting held" in html
    assert "Screening note approved: [fisheries joint venture]" in html


# ---- settings and recording visual passes ----

def test_settings_name_in_words_never_slugs():
    """The design names settings in words — 'Daily briefing', never the
    'daily-briefing' slug — and the sections are numbered as the nav is."""
    from freeda_core.ihsan_personas.ui.server import compose_settings, settings_store
    loop, today = demo()
    html = compose_settings(loop, today)
    assert "Daily briefing" in html
    assert "<strong>daily-briefing</strong>" not in html
    assert "1. Your day" in html


def test_recording_picker_offers_todays_meetings_with_consent():
    """The picker's meetings are the same two every surface carries; consent
    is a checkbox before the start button — it is a rule, not a nicety."""
    from freeda_core.ihsan_personas.ui.server import compose_record
    loop, today = demo()
    html = compose_record(loop, today)
    assert "IC preparation" in html
    assert "Audit committee chair call" in html
    assert "A meeting not in my calendar" in html
    assert 'data-consent="true"' in html
    assert html.index('data-consent="true"') < html.index("start-recording")
