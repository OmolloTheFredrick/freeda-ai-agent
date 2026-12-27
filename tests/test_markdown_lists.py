"""Lists render even when they sit straight under a line of text.

Python-Markdown only starts a list at a block boundary, so ``Steps:\\n1. first``
was swallowed into the paragraph and the phone showed the raw ``- one`` /
``1. first`` markers. It also nests on 4 spaces while GFM uses the marker width
(2 for ``- ``), so a 2-space nested item was flattened into a sibling.
``assistant._to_html`` inserts the blank line and re-indents the nesting.
"""
from __future__ import annotations

from freeda_app.runtime import assistant


def test_bullet_list_right_after_a_line_renders():
    html = assistant._to_html("Here are the items:\n- one\n- two\n")
    assert "<ul>" in html
    assert "<li>one</li>" in html and "<li>two</li>" in html


def test_ordered_list_right_after_a_line_renders():
    html = assistant._to_html("Steps:\n1. first\n2. second\n")
    assert "<ol>" in html
    assert "<li>first</li>" in html and "<li>second</li>" in html


def test_parenthesis_ordered_marker_renders():
    html = assistant._to_html("Steps:\n1) a\n2) b\n")
    assert "<ol>" in html and "<li>a</li>" in html


def test_ordered_list_not_starting_at_one_stays_prose():
    # GFM only lets an ordered list that starts at 1 interrupt a paragraph.
    html = assistant._to_html("I finished 2. then 3. today.\n")
    assert "<ol>" not in html


def test_two_space_nested_list_nests():
    html = assistant._to_html("- top\n  - nested\n- top2\n")
    assert html.count("<ul>") == 2
    assert "<li>top<ul>" in html


def test_ordered_list_with_nested_bullet():
    html = assistant._to_html("1. one\n   - sub\n2. two\n")
    assert "<ol>" in html and html.count("<ul>") == 1


def test_continuation_line_keeps_a_tight_list():
    html = assistant._to_html("- item one\n  continued here\n- item two\n")
    assert "<p>" not in html  # a blank line would make the list loose


def test_separate_lists_around_a_paragraph_both_render():
    html = assistant._to_html("- a\n- b\n\nText\n- c\n")
    assert html.count("<ul>") == 2
    assert "<p>Text</p>" in html


def test_list_dashes_inside_a_code_fence_are_left_alone():
    html = assistant._to_html("```\n- not a list\n```\n")
    assert "<ul>" not in html
    assert "- not a list" in html
