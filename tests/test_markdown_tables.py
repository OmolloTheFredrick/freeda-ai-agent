"""A markdown table renders even when it directly follows a line of text.

Python-Markdown's ``tables`` extension only starts a table at a block boundary,
so a header row placed straight under a paragraph was swallowed into it and the
phone showed the raw ``| a | b |`` pipes. ``assistant._to_html`` inserts the
blank line the extension needs.
"""
from __future__ import annotations

from freeda_app.runtime import assistant


def test_table_right_after_a_line_renders():
    html = assistant._to_html(
        "**Untracked (none gitignored):**\n"
        "| Path | Size | What it is |\n"
        "|---|---|---|\n"
        "| `a/b/` | 316K | build artifact |\n")
    assert "<table>" in html
    assert "<th>Path</th>" in html and "<td>316K</td>" in html
    # No raw pipe rows left in the prose.
    assert "| Path |" not in html


def test_table_with_a_blank_line_still_renders_once():
    html = assistant._to_html("Text\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert html.count("<table>") == 1


def test_two_adjacent_tables_both_convert():
    html = assistant._to_html(
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n| c | d |\n|---|---|\n| 3 | 4 |\n")
    assert html.count("<table>") == 2


def test_pipes_in_a_code_fence_are_left_alone():
    html = assistant._to_html("```\na | b\n|---|---|\n```\n")
    assert "<table>" not in html
    assert "|---|---|" in html


def test_a_lone_pipe_in_prose_is_not_a_table():
    assert "<table>" not in assistant._to_html("Use foo | bar in a shell.\n")
