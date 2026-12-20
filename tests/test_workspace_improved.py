"""The improved workspace preview (``workspace-improved.py``).

It is a separate window that renders ``workspace_improvements.html`` and wires
it to the real ``WorkspaceApi`` bridge. The page is one string and its script
runs inside the webview, so there is no DOM to drive from pytest. These tests
pin the wiring a later edit could silently drop:

- the session-log panel is fed by the real bridge log,
- a project card opens that project's ``Default Session``,
- the ``+ New Project`` button exists below the project cards,
- a mode switch waits for the bridge's gate before the selector moves,
- an approval card sends its chosen option and filled fields,
- the per-session mode store remembers a session's last mode.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "app" / "freeda_app" / "surfaces" / "workspace-improved.py"


def _module():
    """Import ``workspace-improved.py`` (the filename has a hyphen)."""
    spec = importlib.util.spec_from_file_location("workspace_improved", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def improved(monkeypatch, tmp_path):
    module = _module()
    monkeypatch.setenv("FREEDA_SESSION_MODES_PATH", str(tmp_path / "modes.json"))
    return module


# ---------------------------------------------------------------------------
# The bridge log


def test_the_log_panel_is_fed_by_the_bridge_log(improved):
    js = improved._BRIDGE_JS
    # workspace.py calls the global ``log``; the preview must own that name.
    assert "window.log = logLine;" in js
    assert 'document.getElementById(\'sessionLogList\')' in js
    # Bounded like the live panel, and pinned to the newest row.
    assert "while (box.children.length > LOG_MAX) box.firstChild.remove();" in js
    assert "box.scrollTop = box.scrollHeight;" in js


def test_a_bridge_failure_is_written_to_the_log(improved):
    js = improved._BRIDGE_JS
    assert "logLine('bridge error: ' + method" in js


def test_turn_errors_render_before_recovery_without_entering_the_response(improved):
    js = improved._BRIDGE_JS
    assert "function addTurnErrorFold(root, message)" in js
    error = js.index("addTurnErrorFold(root, p.error")
    assert error < js.index("attachRecovery(root)", error)
    assert "appendText('\\n[error] '" not in js
    assert ".improved-turn-error__body" in improved._TRANSPARENCY_CSS


def test_the_session_log_hook_drops_the_mockups_demo_rows(improved):
    html = (
        '<div class="rounded-xl px-2.5 py-2 space-y-1 overflow-y-auto '
        'max-h-[120px] bg-sky-950/20">'
        '<p class="session-log-entry text-[11px] text-[#9cb4df] leading-snug">'
        'tests pass (29 passed).</p>'
        '<div class="session-log-entry"><span class="session-log-time">[12:52:54]</span>'
        '<span class="session-log-text"> loaded 3 earlier messages</span></div>'
        "</div>"
    )
    out = improved._session_log_hook(html)
    assert 'id="sessionLogList"' in out
    assert "tests pass (29 passed)." not in out
    assert "loaded 3 earlier messages" not in out
    assert "Waiting for the bridge" in out


# ---------------------------------------------------------------------------
# Projects, sessions and the new-project button
# ---------------------------------------------------------------------------
def test_a_project_card_carries_the_project_id(improved):
    js = improved._BRIDGE_JS
    assert 'data-project="\' + escAttr(id) + \'"' in js
    assert "PROJECTS[id] = {" in js
    assert "bridgeCall('list_project_sessions'" in js


def test_a_project_click_opens_its_default_session(improved):
    js = improved._BRIDGE_JS
    # Only a session actually titled "Default Session" is auto-opened.
    assert r"/^default\s+session$/i" in js
    assert "if (def) await openProjectSession(def.id" in js
    # Without one, the project's sessions are listed and nothing is opened.
    assert "if (!rows.length)" in js


def test_the_new_project_button_is_rendered_under_the_projects(improved):
    js = improved._BRIDGE_JS
    assert "function newProjectButton()" in js
    # It is appended after the card list in both the empty and the full branch.
    assert js.count("+ newProjectButton()") == 2
    assert "bridgeCall('new_project')" in js
    assert "def new_project(self, path: str = \"\")" in Path(SOURCE).read_text()


def test_a_project_session_transcript_is_rendered(improved):
    js = improved._BRIDGE_JS
    assert "bridgeCall('open_project_session'" in js
    assert "function renderItems(items, target)" in js
    assert "else if (kind === 'tool') toolCard(item, false);" in js


# ---------------------------------------------------------------------------
# Mode gate and per-session mode
# ---------------------------------------------------------------------------
def test_the_mode_selector_waits_for_the_bridge_gate(improved):
    js = improved._BRIDGE_JS
    assert "const res = await bridgeCall('set_mode', key);" in js
    assert "if (!res || res.ok === false)" in js
    # The design's own pickMode only paints after the bridge allowed the switch.
    assert "requestMode(mode);" in js
    assert "window.__origPickMode = window.pickMode;" in js
    # A turn in flight blocks a user switch, as in the live workspace.
    assert "if (busy) { logLine('mode change ignored" in js


def test_a_session_restores_its_own_mode(improved):
    api_cls = improved.ImprovedApi
    assert api_cls.ask is not improved.WorkspaceApi.ask
    assert api_cls.set_mode is not improved.WorkspaceApi.set_mode
    assert api_cls.open_session is not improved.WorkspaceApi.open_session
    assert api_cls.open_project_session is not improved.WorkspaceApi.open_project_session
    assert api_cls.sync_state is not improved.WorkspaceApi.sync_state

    api = object.__new__(api_cls)
    api._chat_title = "Chat A"
    api._open_conv = ""
    assert api._mode_key() == "chat:Chat A"
    api._chat_title = ""
    api._open_conv = "c-123"
    assert api._mode_key() == "code:c-123"
    api._open_conv = ""
    api._client = lambda: None
    assert api._mode_key() == "default"


def test_a_turn_remembers_the_mode_for_its_session(improved):
    api = object.__new__(improved.ImprovedApi)
    api._chat_title = ""
    api._open_conv = "c-9"
    api._remember_mode("code")
    assert improved.stored_session_mode("code:c-9") == "code"
    # Another session keeps its own mode.
    assert improved.stored_session_mode("chat:other", "chat") == "chat"


def test_the_mode_store_round_trips_and_rejects_unknown_modes(improved):
    improved.remember_session_mode("chat:a", "work")
    improved.remember_session_mode("code:b", "code")
    improved.remember_session_mode("chat:a", "terminal")  # not a workspace mode
    assert improved.read_session_modes() == {"chat:a": "work", "code:b": "code"}
    assert improved.stored_session_mode("code:b") == "code"
    assert improved.stored_session_mode("chat:missing", "plan") == "plan"


def test_rewriting_a_session_moves_it_to_the_newest_slot(improved):
    improved.remember_session_mode("chat:a", "work")
    improved.remember_session_mode("chat:b", "plan")
    improved.remember_session_mode("chat:a", "code")
    assert list(improved.read_session_modes()) == ["chat:b", "chat:a"]


def test_the_mode_store_keeps_only_the_newest_entries(improved):
    for i in range(improved.MODE_STORE_MAX + 5):
        improved.remember_session_mode(f"chat:s{i}", "work")
    stored = improved.read_session_modes()
    assert len(stored) == improved.MODE_STORE_MAX
    assert "chat:s0" not in stored
    assert f"chat:s{improved.MODE_STORE_MAX + 4}" in stored
    # The file on disk stays valid JSON with the same keys.
    path = Path(improved._modes_path())
    assert json.loads(path.read_text()) == stored


def test_a_missing_or_broken_store_reads_as_empty(improved, monkeypatch, tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    monkeypatch.setenv("FREEDA_SESSION_MODES_PATH", str(broken))
    assert improved.read_session_modes() == {}
    monkeypatch.setenv("FREEDA_SESSION_MODES_PATH", str(tmp_path / "absent.json"))
    assert improved.read_session_modes() == {}


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------
def test_an_approval_card_sends_its_option_and_fields(improved):
    js = improved._BRIDGE_JS
    assert "approvalFields = Array.isArray(p.fields)" in js
    assert "wrap.dataset.key = key;" in js
    assert "function collectApprovalAnswers()" in js
    # One resolver, with the option and the collected answers.
    assert "bridgeCall('resolve_approval', id, !!approved, option || '', Object.keys(answers).length ? answers : null);" in js
    # The card shows what the broker sent, never just a bare summary.
    assert "p.title || 'Freeda needs your approval'" in js
    assert "p.approve_label || 'Approve'" in js


def test_a_mode_change_card_is_the_live_workspace_one(improved):
    # The gate itself lives in WorkspaceApi and arrives as an approval request,
    # so the preview shows it through the same card.
    js = improved._BRIDGE_JS
    assert "else if (kind === 'approval_request') { addEventBlock('approval requested', p, false); approvalCard(p); }" in js
    assert "else if (kind === 'mode') { if (cur) addEventBlock('mode changed', p, false); if (p.mode) setModeUI(p.mode); }" in js


# ---------------------------------------------------------------------------
# New project
# ---------------------------------------------------------------------------
def test_new_project_refuses_a_path_that_is_not_a_folder(improved, tmp_path):
    api = object.__new__(improved.ImprovedApi)
    missing = tmp_path / "not-here"
    result = api.new_project(str(missing))
    assert result["ok"] is False
    assert "not a folder" in result["error"]


def test_new_project_without_a_window_says_so(improved):
    api = object.__new__(improved.ImprovedApi)
    result = api.new_project("")
    assert result["ok"] is False
    assert "No window" in result["error"]


def test_a_restored_mode_does_not_toast(improved):
    # paintMode(quiet) is what the startup/session restore uses.
    js = improved._BRIDGE_JS
    assert "function setModeUI(mode) { paintMode(mode, true); }" in js
    assert "paintMode(res.mode || key);" in js


# ---------------------------------------------------------------------------
# Narration retention (docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md)
# ---------------------------------------------------------------------------
def test_snapshot_keeps_earlier_text_parts_as_narration(improved):
    # The final text part is the answer; every earlier part stays in Thought
    # process. A tool/thought between two parts must not drop the first.
    js = improved._BRIDGE_JS
    assert "if (block._index === lastTextIndex) appendText(String(block.text || ''));" in js
    assert "else addThoughtBlock(String(block.text || ''), 'Narration', 'message-square-text');" in js


def test_history_keeps_non_final_assistant_parts_as_narration(improved):
    js = improved._BRIDGE_JS
    assert ("if (narration) { addThoughtBlock(item.text || '', item.label || 'Narration', "
            "'message-square-text'); continue; }") in js
    # The old "drop the part" behaviour must be gone.
    assert "// Narration is transient; only the final response is retained in history." not in js


def test_a_replaced_response_part_becomes_narration_not_deleted(improved):
    # A new text part used to remove the previous bubble outright, so live
    # narration was displayed then discarded.
    js = improved._BRIDGE_JS
    retire = js.split("function retireResponseToNarration(turn)")[1].split("function appendText(text)")[0]
    assert "addThoughtBlock(raw, 'Narration', 'message-square-text');" in retire
    append = js.split("function appendText(text)")[1].split("function setTurnMetrics")[0]
    assert "if (turn.replaceResponseOnNextText) retireResponseToNarration(turn);" in append
    assert "turn.finalText.remove()" not in append
    part = js.split("function addLiveTextPart(")[1].split("function liveTextStart")[0]
    assert part.index("turn.replaceResponseOnNextText = true;") < part.index("appendText('')")


def test_a_turn_without_an_answer_keeps_its_text_as_narration(improved):
    js = improved._BRIDGE_JS
    end = js.split("function endAssistant(ok)")[1].split("async function sendUserMessage")[0]
    assert "if (!ok) retireResponseToNarration(cur);" in end
    assert end.index("retireResponseToNarration(cur)") < end.index("cur = null;")
    # History: a text part followed by an error item is narration, not the answer.
    assert "['assistant', 'reasoning', 'tool', 'error'].includes(" in js


def test_voice_starts_off_and_the_toggle_owns_its_state(improved):
    js = improved._BRIDGE_JS
    assert "let speechOn = false;" in js
    toggle = js.split("window.toggleSpeechState = function () {")[1].split("};")[0]
    assert "speechOn = !speechOn;" in toggle
    assert "bridgeCall('toggle_voice', speechOn);" in toggle
    assert "origSpeech" not in js  # the mockup's toggle set the orb to Listening
    sync = js.split("function syncSpeechControl(on)")[1].split("window.toggleSpeechState")[0]
    assert "on ? 'Voice On' : 'Voice Off'" in sync
    assert '<path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>' in sync  # speaker with waves
    assert '<line x1="22" y1="9" x2="16" y2="15"/>' in sync      # muted speaker
    assert 'id="speechStatusLabel" class="tag">Voice Off</span>' in improved.build_page()
    assert 'os.environ["FREEDA_TTS"] = "0"' in SOURCE.read_text()


def test_home_nav_swaps_the_centre_column_to_the_homepage(improved):
    page = improved.build_page()
    assert '<span>Home</span>' in page
    assert 'id="homeNavBtn"' in page and "showHome(this)" in page
    # Home is the first nav entry, above Chats and Projects.
    assert page.index("<span>Home</span>") < page.index("<span>Chats</span>")
    assert page.index("<span>Chats</span>") < page.index("<span>Projects</span>")
    # The overlay is inside <main> (the centre column) and holds an iframe.
    main = page.split("<main class=", 1)[1].split("</main>", 1)[0]
    assert 'id="homeView"' in main and 'id="homeFrame"' in main
    # It loads the page through the bridge into the iframe, and any other nav
    # item hides it again.
    assert "bridgeCall('home_html')" in page and "frame.srcdoc = html" in page
    assert "if (nb && nb.id !== 'homeNavBtn') hideHome();" in page
    # The view is shown on start once the bridge is ready (with a retry).
    assert "function bootHomeView()" in page
    assert "addEventListener('pywebviewready', bootHomeView)" in page
    assert "document.body.dataset.homeBooted" in page


def test_thought_count_matches_the_mobile_journal_rule(improved):
    js = improved._BRIDGE_JS
    # Only step blocks are counted; UI-only rows carry data-step="0".
    assert "filter((n) => n.dataset.step !== '0')" in js
    assert "if (step === false) detail.dataset.step = '0';" in js
    # The UI-only events are not steps (mobile's journal never records them).
    for call in (
        "addEventBlock('turn_start', { mode: currentMode, active: true }, false)",
        "addEventBlock('turn complete', { status: 'done' }, false)",
        "addEventBlock('mode changed', p, false)",
        "addEventBlock('IDE activity', { kind: p.kind || 'event' }, false)",
        "addEventBlock(p.event || 'event', p.payload || {}, false)",
        "addEventBlock('approval requested', p, false)",
        "addEventBlock('approval closed', p, false)",
        "'context compaction', { phase: 'start', reason: p.reason || 'Compacting context' }, false",
    ):
        assert call in js, call
    # status rows are not steps; model rows are (the journal records `model`).
    assert "eventName !== 'status'" in js
    assert "kind: 'model', icon: 'cpu', label: 'Model / agent'" in js
    # reasoning splits at each non-reasoning block, mirroring the fold.
    assert js.count("delete liveParts['chat-reasoning'];") >= 3
    # ImprovedApi inherits the accessor from the base WorkspaceApi.
    assert hasattr(improved.ImprovedApi, "home_html")


def test_finished_step_count_comes_from_the_journal_fold(improved):
    js = improved._BRIDGE_JS
    # One canonical counter mirrors live_turn.fold_step_count (answer included).
    assert "function countFoldSteps(blocks)" in js
    assert "if (k === 'tool') continue;" in js
    assert "function stepCountFor(snap)" in js
    assert "typeof snap.step_count === 'number'" in js
    # Both idle and explicit finish reconcile from the bridge snapshot before
    # the assistant handle is cleared.
    assert "async function reconcileThoughtCount(turn)" in js
    assert "bridgeCall('live_turn_snapshot')" in js
    assert "await reconcileThoughtCount(turn);" in js
    assert "endAssistant(status === 'complete')" in js
    # A restart re-applies the fold to the newest loaded turn.
    assert "async function reconcileLatestRenderedTurn()" in js
    assert js.count("reconcileLatestRenderedTurn();") >= 2


def test_raw_idle_does_not_close_a_turn_before_the_bridge_finishes_it(improved):
    js = improved._BRIDGE_JS
    idle = js.split("function liveIdle() {", 1)[1].split("// -- mode", 1)[0]
    assert "settleAssistantFromBridge.call(window.FreedaBridge, finishing, false);" in idle
    assert "endAssistant(true)" not in idle
    settle = js.split("async function settleAssistantFromBridge(turn, explicitDone)", 1)[1]
    assert "snapshotMatchesCurrentTurn(snapshot, turn)" in settle
    assert "['complete', 'error', 'stopped'].includes(status)" in settle
    assert "turn.status.textContent = 'Finishing…'" in settle


def test_completion_recovers_the_saved_final_reply_before_closing(improved):
    js = improved._BRIDGE_JS
    settle = js.split("async function settleAssistantFromBridge(turn, explicitDone)", 1)[1]
    assert "bridgeCall('live_turn_snapshot')" in settle
    assert "restoreFinalReply(turn, snapshot)" in settle
    assert "finalReplyFromSnapshot(snapshot)" in js
    assert "blocks[i].kind === 'text'" in js
    matcher = js.split("function snapshotMatchesCurrentTurn(snapshot, turn)", 1)[1].split(
        "function finalReplyFromSnapshot", 1)[0]
    assert "actual.includes(expected)" in matcher
    assert "updatedAt >= activeTurnStartedAt - 2000" in matcher
    done = js.split("else if (kind === 'done') {", 1)[1].split("else if (kind === 'mode')", 1)[0]
    assert "settleAssistantFromBridge.call(this, finishing, true)" in done
    # ``_run`` lives in the extracted events leaf since the workspace split.
    source = (ROOT / "app" / "freeda_app" / "surfaces" / "wsapi_events.py").read_text()
    run = source.split("def _run(self, text: str) -> None:", 1)[1].split(
        "def set_mode(", 1)[0]
    assert run.index("self._finish_chat_journal(\"error\" if error else \"complete\"") < run.index(
        "self._emit(\"done\", {})")


def test_status_label_also_updates_the_header_pill(improved):
    """The turn pill names the step in flight like the phone, not just Thinking."""
    js = improved._BRIDGE_JS
    assert "cur.status.textContent = String(p.label)" in js
    # The status row still renders in the fold, uncounted, unchanged.
    assert "addEventBlock(eventName, p, p.step !== false && eventName !== 'status')" in js


