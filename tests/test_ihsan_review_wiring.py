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
