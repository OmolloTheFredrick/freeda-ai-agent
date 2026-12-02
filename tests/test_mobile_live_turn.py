"""The mobile chat mirrors the improved workspace's expandable turn layout.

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


def test_remote_turn_has_separate_thought_and_tool_sections():
    src = _src()
    assert 'Thought process</Text>' in src
    assert 'Tool calls</Text>' in src
    assert 'function splitTurnBlocks(' in src
    assert 'function ToolCallBlock(' in src
    assert 'setThoughtsOpen' in src and 'setToolsOpen' in src


def test_history_recovery_uses_durable_id_and_updates_the_rendered_turn():
    src = _src()
    assert 'id: turn.id, session: turn.session' in src
    assert 'turn.id && turn.id === currentSavedTurnId ? turn.recovery : undefined' in src
    assert 'history:${turn.ts ??' not in src
    assert 'if (!savedTurn || savedTurn.id !== updatedTurn.id) return message;' in src
    assert 'msg.turn.id === liveRecovery?.id' in src


def test_remote_turn_narration_stays_visible_until_replaced():
    # The current narration is shown as page text while live. Completed answers
    # then render through the existing page-style response path below the folds.
    src = _src()
    assert "const liveText = active ? cleanStream(narration) : '';" in src
    assert '{!!liveText && <Text style={styles.liveNarration}>{liveText}</Text>}' in src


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


def test_local_narration_persists_through_a_step():
    # A tool/thought step must not clear the phone's local narration: it stays in
    # the fold tail until the next text part replaces it. `step()` therefore no
    # longer resets `localStreamRef`, and the text event resets its merge base
    # only when a new (non-text) block lands.
    src = _src()
    step = src.split("const step = () => {")[1].split("};", 1)[0]
    assert "localStreamRef.current = '';" not in step
    assert "localReasoningRef.current = '';" in step
    assert ("const base = tail && tail.kind === 'text' ? localStreamRef.current : '';"
            in src)
    assert "mergeBlock('text', stream);" in src


def test_reply_drops_the_trailing_text_only_when_it_is_the_answer():
    # On `reply`, only drop the trailing text block when it is the answer the
    # bubble shows; a trailing narration part stays in the fold
    # (narration-retention plan, decision 0136).
    src = _src()
    assert "const answer = String(ev.text || '').trim();" in src
    assert "if (!answer || text === answer) replyBlocks.splice(i, 1);" in src
    # The old unconditional delete must be gone.
    assert "if (replyBlocks[i].kind === 'text') { replyBlocks.splice(i, 1); break; }" not in src
