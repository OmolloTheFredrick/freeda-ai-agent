"""The phone's adopted (remote) turn must not double-render its narration.

When this device watches a turn started on another device, ``TurnProgress``
already shows the in-flight text as the fold tail, replaced in place as it
streams. The adopted block also rendered a reply bubble with the same text, so a
live remote turn showed its narration twice -- once under the fold line and once
as a bubble.

The screen is React Native (``src/app/index.tsx``), so there is no DOM to drive
from pytest; as with ``test_workspace_fold.py`` this pins the structure the fix
relies on, so a later edit cannot quietly bring the duplicate bubble back.
"""
from __future__ import annotations

import pathlib

_INDEX = (
    pathlib.Path(__file__).resolve().parents[1]
    / "freeda-mobile" / "expo-freda-mobile" / "src" / "app" / "index.tsx"
)


def _src() -> str:
    return _INDEX.read_text(encoding="utf-8")


def test_adopted_reply_bubble_waits_until_the_turn_stops():
    # The adopted block's reply bubble must not render while the turn is still
    # actively streaming: its narration is already on screen in the fold (the
    # tail when collapsed, the body's Response block when open).
    src = _src()
    assert "{adopted && (" in src, "the adopted block moved; update this guard"
    block = src.split("{adopted && (", 1)[1].split("{isThinking && (", 1)[0]
    assert "adopted.status !== 'active'" in block
    assert "{!!adoptedText && !responseShown" in block


def test_remote_turn_narration_lives_in_the_fold_while_active():
    # The fold keeps the live text in its tail while the turn runs and drops it
    # once done -- replaced in place, not appended as a second bubble.
    src = _src()
    assert "const liveText = active ? cleanStream(narration) : '';" in src
    assert "{!open && !!liveText && (" in src


def test_narration_never_falls_back_to_the_joined_text():
    # `text` joins every narration part, so falling back to it in the tail
    # appended each part ("...path.This is"). The tail must use `stream` (the
    # part in flight) and only fall back to `text` when the snapshot has no
    # parts at all.
    src = _src()
    assert ("turn.stream || ((turn.blocks && turn.blocks.length) ? '' : turn.text) || ''"
            in src)
    # A blanket `stream || text` is the bug: it shows every part during a tool
    # call, when the server sets `stream` to "".
    assert "String(turn.stream || turn.text || '')" not in src
