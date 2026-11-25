"""The desktop turn fold (master plan W16, Phase 3.1).

Every Freeda turn in the desktop workspace now renders like the phone's: a fold
line (status dot, step label, step count and device, chevron), with the turn's
work -- thoughts, tool calls and notices -- inside a fold body that is hidden
until the line is opened, and the reply bubble kept visible below.

The page is one string (``workspace.PAGE``) and the script runs inside the
webview, so there is no DOM to drive from pytest. These tests pin the structure
the fold relies on -- the collapse rule, where work is routed, and the two
places turns are rebuilt (history and the older-page merge) -- so a later edit
cannot silently drop the fold or unhide the work by default.
"""
from __future__ import annotations

import re

import workspace


def _script() -> str:
    """The page's main script body (the second inline ``<script>`` block)."""
    blocks = re.findall(r"<script>(.*?)</script>", workspace.PAGE, re.S)
    assert blocks, "workspace.PAGE has no inline script"
    return blocks[-1]


def test_fold_body_is_hidden_until_the_line_is_opened():
    # Collapsed by default: only a turn with `.fold-open` shows its work.
    assert ".turn:not(.fold-open) > .fold-body" in workspace.PAGE
    script = _script()
    # `botTurn` builds the fold closed and the line toggles the class on click.
    assert "function botTurn()" in script
    assert 'data-open="0"' in script
    assert "classList.toggle('fold-open'" in script


def test_turn_exposes_a_fold_body_and_a_line_setter():
    script = _script()
    assert "function turnBody(turn)" in script
    assert "function setFold(turn, state)" in script
    # The step count / device meta reads the body's child count.
    assert "function foldMetaText(turn, device)" in script
    assert "turn.querySelector('.fold-body')" in script


def test_work_is_routed_into_the_fold_body_not_the_turn():
    script = _script()
    # Thoughts, tool cards and notices go to the body, so collapsing the fold
    # hides them without hiding the reply bubble (which stays in `.turn`).
    assert "turnBody(curTurn).appendChild(det)" in script  # reasoning
    assert "turnBody(curTurn).appendChild(d)" in script    # tool card
    assert "turnBody(liveTurn).appendChild(n)" in script   # notice


def test_history_turns_keep_one_completed_fold():
    script = _script()
    # `transcriptItemsFrag` labels each history turn `Completed` and settles the
    # tone to done after every part is placed.
    assert "turn.dataset.foldLabel = 'Completed'" in script
    assert "setFold(turn, { label: 'Completed', tone: 'done' })" in script


def test_older_page_merge_keeps_a_single_fold():
    script = _script()
    # When a page boundary splits one turn in two, the continuation's work moves
    # into the destination's fold body and the second fold line is dropped, so
    # the merged turn shows one fold, not two.
    assert "dst.querySelector('.fold-body')" in script
    assert "src.querySelector('.fold-body')" in script
    assert "classList.contains('fold')" in script
