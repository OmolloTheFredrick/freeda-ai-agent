"""The review panel: nothing goes out unseen."""
import pytest
from freeda_core.ihsan_personas.items import Item
from freeda_core.ihsan_personas.ui.surfaces.review import (
    render_draft_card, render_review_panel, validate_review_html,
)


def approval_item(iid="i1", title="chase to the ministry"):
    return Item(item_id=iid, function="governance", type_label="approval",
                title=title, urgency="important", needs_ceo=True)


def test_single_draft_panel_holds_the_contract():
    html = render_review_panel([(approval_item(), "Dear Minister, following up on our letter of…")])
    assert validate_review_html(html) == []
    assert "Dear Minister, following up on our letter of…" in html


def test_the_full_draft_is_visible_not_a_summary():
    long_draft = "paragraph one. " * 100 + "the final line of the draft."
    html = render_review_panel([(approval_item(), long_draft)])
    assert "the final line of the draft." in html   # the end renders — nothing truncated


def test_the_four_buttons_use_the_spec_labels():
    html = render_review_panel([(approval_item(), "draft")])
    assert "Approve and send" in html and "Remind me later" in html
    # and there is no bare 'Approve' button — approving is approving-to-send
    assert ">Approve<" not in html


def test_approve_all_is_a_panel_not_a_blind_action():
    cards = [(approval_item(f"m{i}", f"meeting time {i}"), f"draft {i}") for i in range(3)]
    html = render_review_panel(cards, kind="meeting times")
    assert validate_review_html(html) == []
    assert html.count("draft-card") == 3
    assert "3 drafts waiting; each is decided on its own" in html
    # every draft carries its own four buttons — 3 × approve-and-send, no single batch send
    assert html.count("Approve and send") == 3


def test_no_blind_batch_anywhere():
    html = render_review_panel([(approval_item(), "draft")])
    assert 'data-action="approve-all"' not in html
    assert validate_review_html(html + 'data-action="approve-all"') != []


def test_undo_note_on_every_card():
    cards = [(approval_item("a"), "x"), (approval_item("b"), "y")]
    html = render_review_panel(cards)
    assert html.count("15 seconds to undo") == 2


def test_a_panel_never_opens_empty():
    with pytest.raises(ValueError, match="never opens empty"):
        render_review_panel([])


def test_button_actions_are_exactly_the_kernel_vocabulary():
    html = render_draft_card(approval_item(), "draft")
    for action in ("approve", "edit", "reject", "remind-me-later"):
        assert f'data-action="{action}"' in html
