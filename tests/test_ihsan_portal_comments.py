"""W9.5: comment visibility — private by default, widening only, the AI rule."""
from datetime import date, timedelta

import pytest
from freeda_core.ihsan_personas.portal_comments import (
    CommentError, PaperComment, widen,
)

MEETING = date(2026, 1, 19)


def comment(**kw):
    kw.setdefault("comment_id", "c1")
    kw.setdefault("author", "member-a")
    kw.setdefault("paper", "CEO report")
    kw.setdefault("meeting_date", MEETING)
    return PaperComment(**kw)


def test_private_is_the_default_and_seen_by_no_one_else():
    c = comment()
    assert c.visibility == "only-me"
    assert c.visible_to("the-author") is True
    for role in ("ceo", "ceo-agent", "member", "anyone"):
        assert c.visible_to(role) is False


def test_private_notes_deleted_30_days_after_the_meeting():
    c = comment()
    assert c.due_for_deletion(MEETING + timedelta(days=29)) is False
    assert c.due_for_deletion(MEETING + timedelta(days=30)) is True


def test_shared_comments_keep_seven_years():
    c = comment()
    widen(c, "everyone")
    assert c.due_for_deletion(MEETING + timedelta(days=31)) is False
    assert c.due_for_deletion(c.created_on + timedelta(days=365 * 7)) is True


def test_the_agent_reads_chosen_comments_only_because_the_ceo_is_chosen():
    c = comment()
    widen(c, "people-i-choose", chosen_readers=["member-b"])
    assert c.visible_to("ceo") is False
    assert c.visible_to("ceo-agent") is False     # not chosen: the AI never sees it
    widen(c, "people-i-choose", chosen_readers=["member-b", "ceo"])
    assert c.visible_to("ceo") is True
    assert c.visible_to("ceo-agent") is True      # only because she is among the chosen


def test_everyone_includes_the_ceo_and_her_ai():
    c = comment()
    widen(c, "everyone")
    assert c.visible_to("ceo-agent") is True


def test_visibility_never_narrows():
    c = comment()
    widen(c, "everyone")
    with pytest.raises(CommentError, match="never narrows"):
        widen(c, "only-me")
    with pytest.raises(CommentError, match="never narrows"):
        widen(c, "people-i-choose")


def test_unknown_visibility_raises():
    c = comment()
    with pytest.raises(CommentError):
        widen(c, "the-world")
