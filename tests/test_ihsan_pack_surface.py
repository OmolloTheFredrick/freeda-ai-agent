"""The board pack: nine papers in fixed order, update lines, online-only."""
import pytest
from freeda_core.ihsan_personas.ui.surfaces.pack import (
    PACK_ORDER, Paper, render_pack_list, render_paper_view, validate_pack_html,
)


def paper(key, **kw):
    kw.setdefault("title", key.capitalize())
    kw.setdefault("purpose", "For information")
    kw.setdefault("state", "new")
    return Paper(key, **kw)


def test_nine_papers_in_fixed_order():
    papers = [paper(k) for k in reversed(PACK_ORDER)]  # arrival order irrelevant
    html = render_pack_list(papers)
    assert validate_pack_html(html) == []
    positions = [html.index(f'data-paper="{k}"') for k in PACK_ORDER]
    assert positions == sorted(positions)


def test_missing_papers_render_coming_soon():
    html = render_pack_list([paper("agenda")])
    assert html.count('data-state="coming-soon"') == 8


def test_every_paper_carries_its_purpose_mark():
    with pytest.raises(ValueError, match="no third mark"):
        paper("agenda", purpose="For discussion").validate()


def test_updated_papers_must_say_what_changed():
    with pytest.raises(ValueError, match="what changed"):
        paper("CEO report", state="updated").validate()
    p = paper("CEO report", state="updated", updated_what_changed="cash figure corrected")
    html = render_pack_list([p])
    assert "cash figure corrected" in html
    assert "Show changes" in html


def test_unknown_papers_raise():
    with pytest.raises(ValueError, match="not one of the nine"):
        paper("appendix").validate()


def test_inside_a_paper_prev_next_follow_the_agenda():
    middle = render_paper_view(paper("CEO report"), 3)
    assert 'data-nav="previous"' in middle and 'data-nav="next"' in middle
    first = render_paper_view(paper("agenda"), 0)
    assert 'data-nav="previous"' not in first
    last = render_paper_view(paper("reserved matters and resolutions"), 8)
    assert 'data-nav="next"' not in last


def test_comment_box_defaults_to_only_me():
    html = render_paper_view(paper("agenda"), 0)
    assert 'data-default="Only me"' in html
    assert "<option selected>Only me</option>" in html


def test_online_only_papers_say_so():
    sensitive = paper("reserved matters and resolutions", online_only=True)
    html = render_paper_view(sensitive, 8)
    assert "never kept on the device" in html
    listed = render_pack_list([sensitive])
    assert 'data-sensitive="true"' in listed
