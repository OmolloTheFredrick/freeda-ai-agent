"""The board portal: the second view — one button per item, minutes never voted."""
import pytest
from freeda_core.ihsan_personas.ui.surfaces.portal import (
    COMMENT_DEFAULT, COMMENT_VISIBILITY, FOR_YOU_ACTIONS, ForYouItem, MemberContext,
    render_portal_home, validate_portal_html,
)


def member(**kw):
    kw.setdefault("name", "Amina")
    kw.setdefault("groups", ("board",))
    return MemberContext(**kw)


def test_portal_home_holds_the_contract():
    html = render_portal_home(member(), [])
    assert validate_portal_html(html) == []


def test_each_item_has_exactly_one_button():
    items = [ForYouItem("1", "written resolution: signatory change", "sign", due="Jan 22"),
             ForYouItem("2", "resolution between meetings", "vote", due="Jan 25")]
    html = render_portal_home(member(), items)
    assert html.count('one-button') == 2   # one control per item, no more
    # the rows navigate to the page where the action lives — they never
    # perform it themselves: a click here must not post a signature
    assert 'href="/portal/sign"' in html
    assert 'data-action' not in html


def test_minutes_are_never_voted_on():
    with pytest.raises(ValueError, match="never voted"):
        ForYouItem("3", "draft minutes", "vote", kind="minutes").validate()
    # the valid path: minutes carry comment
    ForYouItem("3", "draft minutes", "comment", kind="minutes").validate()


def test_unknown_actions_raise():
    with pytest.raises(ValueError, match="not a for-you action"):
        ForYouItem("4", "something", "send").validate()


def test_the_six_actions_are_fixed():
    assert FOR_YOU_ACTIONS == frozenset({"sign", "vote", "approve", "comment", "declare", "read"})


def test_continue_reading_only_while_papers_unread():
    html = render_portal_home(member(papers_read=3, papers_total=6), [])
    assert "You have read 3 of 6" in html
    assert "Continue reading" in html
    done = render_portal_home(member(papers_read=6, papers_total=6), [])
    assert "Continue reading" not in done


def test_members_never_see_the_agent_workspace():
    html = render_portal_home(member(), [])
    assert "Speak" not in html and "Needs you" not in html


def test_messages_carry_the_unread_count():
    html = render_portal_home(member(unread_messages=4), [])
    assert '<span class="unread">4</span>' in html


def test_comment_visibility_defaults_to_only_me():
    assert COMMENT_DEFAULT == "Only me"
    assert len(COMMENT_VISIBILITY) == 3
    assert COMMENT_VISIBILITY[0] == "Only me"  # private first, widening is a choice
