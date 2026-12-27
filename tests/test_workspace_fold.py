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

from freeda_app.surfaces import workspace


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


def test_status_branch_keeps_an_attribution_off_the_fold_label():
    script = _script()
    # A reloaded code conversation used to read `OpenCode · <model> · N tools`
    # as its fold label: the woven turn's attribution line leaked into
    # `dataset.foldLabel`. The line stays the chip below the turn, so the fold
    # keeps reading `Completed` (or the stored outcome).
    assert "if (it.label && !it.attribution) turn.dataset.foldLabel = it.label;" in script


def _status_items(messages):
    return [i for i in workspace._OpenCodeProjectService._transcript_items(messages)
            if i.get("kind") == "status"]


def test_woven_turn_attribution_is_flagged_not_treated_as_a_step():
    msg = {"type": "woven", "role": "assistant", "id": "m1", "backend": "opencode",
           "model": "tokenharbor/deepseek-v4.1-flash:free",
           "blocks": [{"type": "tool", "name": "bash", "args": {}, "result": "ok"},
                      {"type": "text", "text": "done"}],
           "text": "done"}
    status = _status_items([msg])
    assert status, "the woven turn carries an attribution line"
    label = status[-1]["label"]
    assert "OpenCode" in label and "tokenharbor" in label and "1 tool" in label
    assert status[-1].get("attribution") is True


def test_assistant_status_line_is_an_attribution():
    msg = {"type": "assistant", "id": "a1", "model": {"id": "opencode/big-pickle"},
           "content": [{"type": "text", "text": "hi"}], "tokens": {"output": 12}}
    status = _status_items([msg])
    assert status and status[0].get("attribution") is True
    assert "tok" in status[0]["label"]


def test_a_finished_turn_reads_thought_for_its_duration():
    # Phase 4: a finished fold leads with how long it took, from the journal's
    # started_at/finished_at, instead of a flat `Completed`.
    script = _script()
    assert "function foldElapsedMs(snapshot)" in script
    assert "function foldDuration(ms)" in script
    assert "return { label: ms ? 'Thought for ' + foldDuration(ms) : 'Completed', tone: 'done' };" in script
    # This window's own turn is timed from its start to its finish.
    assert "curTurnStartedAt = Date.now();" in script
    assert "'Thought for ' + foldDuration(ms) : 'Completed'" in script


def test_reasoning_has_one_shared_renderer():
    # Live, adopted and history all build the reasoning row the same way.
    script = _script()
    assert "function reasonCard(text, label)" in script
    assert "reasonCard('', 'reasoning')" in script       # the desktop's own turn
    assert "reasonCard(text, 'reasoning')" in script     # an adopted turn
    assert "reasonCard(it.text, 'reasoning')" in script  # history
    # The old inline duplicate is gone: the reasoning label is written once.
    assert script.count('text-violet-200">reasoning') == 1


def test_tool_rows_share_one_renderer():
    # Adopted tool blocks are painted by historyTool -- the same live/history
    # card -- so there is no second tool markup to drift.
    script = _script()
    assert "historyTool(a.turn, {" in script
    adopted = script.split("function adoptedBlockNode(block)")[1].split("function paintAdoptedProgress")[0]
    assert "arguments sent" not in adopted


def test_a_real_outcome_status_still_labels_the_fold():
    # Only the backend/model lines are attribution; a genuine run outcome is the
    # step the fold should read.
    status = _status_items([{"type": "idle", "outcome": "cancelled"}])
    assert status and status[0]["label"] == "cancelled"
    assert not status[0].get("attribution")


def test_narration_persists_until_the_next_part_replaces_it():
    # Phase 4 follow-up: an in-between narration part is not folded the moment a
    # thought, tool, notice or compaction follows it -- it stays on screen until
    # the next text part replaces it, then folds into the body as a `response`
    # foldable. Folding on the boundary made the narration flash and vanish.
    script = _script()
    assert "function answerCard(text)" in script
    fold = script.split("function foldTextPart()")[1].split("function appendReasoning")[0]
    assert "turnBody(curTurn).appendChild(answerCard(curRaw))" in fold
    assert "curText.remove" in fold
    # Each structural boundary only marks the part done; it does not fold it, so
    # the narration keeps its place on screen until the next part arrives.
    reasoning = script.split("function appendReasoning(t, seq)")[1].split("function endReasoning")[0]
    assert "curTextDone = true;" in reasoning
    assert "foldTextPart();" not in reasoning
    tool = script.split("function toolStart(p)")[1].split("function toolEnd")[0]
    assert "curTextDone = true;" in tool
    assert "foldTextPart();" not in tool
    assert "endReasoning(); curTextDone = true; appendTurnItem(curTurn, noticeChip(p), p);" in script
    compaction = script.split("function codeCompaction(p = {})")[1].split("else if (p.phase === 'delta')")[0]
    assert "curTextDone = true;" in compaction
    assert "foldTextPart();" not in compaction
    # The next text part folds the one on screen, so it is replaced in place.
    append = script.split("function appendText(t, seq)")[1].split("/* ---------- Live OpenCode transcript")[0]
    assert "if (curText && curTextDone) foldTextPart();" in append


def test_append_text_reuses_one_bubble_per_part():
    # `appendText` grows the one bubble it owns; when a step marked the part done
    # it first folds the old bubble, so the new part is replaced in place instead
    # of stacking bubbles as the turn runs.
    script = _script()
    append = script.split("function appendText(t, seq)")[1].split("/* ---------- Live OpenCode transcript")[0]
    assert "if (!curText) {" in append
    assert "curTurn.appendChild(curText)" in append
    assert "curRaw += t" in append


def test_live_transcript_persists_text_until_the_next_part():
    # The watched OpenCode transcript: a text part stays a visible bubble through
    # any thought, tool, notice or compaction that follows it, and only folds
    # when the next text part starts (`liveTextStart`).
    script = _script()
    assert "function liveFoldText()" in script
    fold = script.split("function liveFoldText()")[1].split("function liveTextStart")[0]
    assert "turnBody(liveTurn).appendChild(answerCard(s.raw))" in fold
    assert "s.el.remove" in fold
    start = script.split("function liveTextStart(p)")[1].split("function liveTextDelta")[0]
    assert "liveFoldText();" in start
    for caller in ("liveReasonStart", "liveToolStart", "liveItem"):
        body = script.split(f"function {caller}(p)")[1].split("function ", 1)[0]
        # Only an error item ends the turn's narration, so only it folds.
        body = body.replace("if (p.kind === 'error') liveFoldText();", "")
        assert "liveFoldText();" not in body, caller
    compaction = script.split("function liveCompaction(p)")[1].split("else if (p.phase === 'delta')")[0]
    assert "liveFoldText();" not in compaction


def test_history_keeps_only_the_last_assistant_as_a_bubble():
    # A reopened turn's earlier assistant text is narration, not a reply: it
    # folds into the body, leaving one reply bubble -- the last assistant text.
    script = _script()
    assert "const narrationOnly = new Set();" in script
    assert "if (assistantAt >= 0) narrationOnly.add(assistantAt);" in script
    assert "if (narrationOnly.has(i)) {" in script
    assert "turnBody(turn).appendChild(answerCard(it.text));" in script


def test_older_page_merge_folds_the_older_answer():
    # When a page boundary splits one turn, the older page's visible reply is no
    # longer the turn's answer once the newer parts follow it: the merge folds
    # it into the destination body before moving the newer work across.
    script = _script()
    merge = script.split("const frag = transcriptItemsFrag(d.items, { live: false })")[1]
    merge = merge.split("stream.insertBefore(frag")[0]
    assert "classList.contains('card-bot')" in merge
    assert "dstBody.appendChild(answerCard(raw));" in merge


def test_folded_narration_is_not_a_step():
    # Folding reply text into the body must not inflate the fold's step count:
    # `answerCard` is tagged and `foldWorkCount` skips it, so the count still
    # reads thoughts/tools/notices only.
    script = _script()
    assert "det.dataset.narration = '1';" in script
    count = script.split("function foldWorkCount(turn)")[1].split("function foldMetaText")[0]
    assert "child.dataset.narration === '1'" in count


def test_adopted_live_bubble_shows_the_current_part_not_the_whole_text():
    # A watched turn's bubble is its current response: `stream` (the trailing
    # part) while it runs, `reply` when it stops. The full `text` joins every
    # part, so drawing it in one bubble appended each narration as it streamed.
    # A turn that errored or was stopped has no answer: its narration must stay
    # in the fold instead of filling the bubble (the recurring "reopened showing
    # Now I'll edit..." bug).
    script = _script()
    assert "const failed = snapshot.status === 'error' || snapshot.status === 'stopped';" in script
    assert "const text = String(snapshot.reply || (failed ? '' : (snapshot.stream || '')) || '');" in script
    upd = script.split("function updateAdoptedLive(snapshot)")[1].split("function adoptLiveTurn")[0]
    assert "snapshot.text" not in upd


def test_adopted_body_folds_narration_and_drops_the_latest_part():
    # Text parts are narration: they fold as `answerCard` rows, and the latest
    # text block (the bubble's content) is left out of the body so it is not
    # shown twice -- even after a tool follows it.
    script = _script()
    node = script.split("function adoptedBlockNode(block)")[1].split("function paintAdoptedProgress")[0]
    assert "if (kind === 'text') return answerCard(text);" in node
    paint = script.split("function paintAdoptedProgress")[1].split("function updateAdoptedLive")[0]
    assert "let lastText = -1;" in paint
    assert "if (b.kind === 'text') lastText = i;" in paint
    assert "if (i !== lastText) paint(b, i);" in paint


def test_a_failed_or_stopped_turn_keeps_its_last_narration_in_the_fold():
    # A failed/stopped turn's bubble is empty, so the last text block must not be
    # skipped -- otherwise its final narration was displayed then discarded.
    script = _script()
    paint = script.split("function paintAdoptedProgress")[1].split("function updateAdoptedLive")[0]
    assert "const ended = snapshot && (snapshot.status === 'error' || snapshot.status === 'stopped');" in paint
    assert "(reply ? String(blocks[lastText].text || '').trim() !== reply : ended)) lastText = -1;" in paint
    upd = script.split("function updateAdoptedLive(snapshot)")[1].split("function adoptLiveTurn")[0]
    assert "} else if (failed && !text && prev && !a.freezeProgress) {" in upd


def test_history_narration_items_render_in_the_fold():
    # Turns rebuilt from the journal emit `narration` items; desktop history used
    # to drop them silently.
    frag = _script().split("function transcriptItemsFrag")[1]
    assert "} else if (it.kind === 'narration') {" in frag
    assert "turnBody(turn).appendChild(answerCard(it.text));" in frag


def test_a_live_error_folds_narration_instead_of_appending_to_it():
    script = _script()
    assert "appendText('\\n[error] '" not in script
    err = script.split("else if (kind === 'error') {")[1].split("else if (kind === 'notice')")[0]
    assert err.index("foldTextPart();") < err.index("errorCard(")
    live = script.split("function liveItem(p)")[1].split("let liveCompact")[0]
    assert "if (p.kind === 'error') liveFoldText();" in live


def test_folded_text_is_labelled_narration():
    card = _script().split("function answerCard(text)")[1].split("function foldTextPart")[0]
    assert ">narration</span>" in card
