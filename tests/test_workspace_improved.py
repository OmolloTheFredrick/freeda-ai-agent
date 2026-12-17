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
SOURCE = ROOT / "workspace-improved.py"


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
# ---------------------------------------------------------------------------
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
    assert "function renderItems(items)" in js
    assert "else if (kind === 'tool') logLine(" in js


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
    assert "data-approval-field" in js
    assert "data-approval-option" in js
    # One resolver, with the option and the collected answers.
    assert "bridgeCall('resolve_approval', id, !!approved, option || '', payload)" in js
    assert "const payload = Object.keys(answers).length ? answers : null;" in js
    # The card shows what the broker sent, never just a bare summary.
    assert "esc(p.title || 'Approval needed')" in js
    assert "esc(p.approve_label || 'Approve')" in js


def test_a_mode_change_card_is_the_live_workspace_one(improved):
    # The gate itself lives in WorkspaceApi and arrives as an approval request,
    # so the preview shows it through the same card.
    js = improved._BRIDGE_JS
    assert "else if (kind === 'approval_request') { approvalCard(p); }" in js
    assert "else if (kind === 'mode') { if (p.mode) setModeUI(p.mode); }" in js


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
    source = (ROOT / "workspace.py").read_text()
    run = source.split("    def _run(self, text: str) -> None:", 1)[1].split(
        "    def set_mode(", 1)[0]
    assert run.index("self._finish_chat_journal(\"error\" if error else \"complete\"") < run.index(
        "self._emit(\"done\", {})")


def test_status_label_also_updates_the_header_pill(improved):
    """The turn pill names the step in flight like the phone, not just Thinking."""
    js = improved._BRIDGE_JS
    assert "cur.status.textContent = String(p.label)" in js
    # The status row still renders in the fold, uncounted, unchanged.
    assert "addEventBlock(eventName, p, p.step !== false && eventName !== 'status')" in js


def test_home_html_is_the_static_homepage(improved):
    import workspace

    html = workspace._home_page()
    assert "AI Assistant Workspace" in html
    assert "<textarea" not in html  # display-only: no chat prompt box
    assert "AI Assistant Workspace" in workspace.WorkspaceApi().home_html()


def test_home_html_renders_the_owner_notifications(improved, tmp_path, monkeypatch):
    """The header bell shows the store's notifications now the widget is gone."""
    import workspace
    from freeda_core import access, notifications as store

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    store.add(access.OWNER_LOCAL, "Career briefing ready", "5 new matches",
              level="success", source="Career")

    html = workspace.WorkspaceApi().home_html()
    assert "Career briefing ready" in html
    # The in-page notifications widget was removed; the header bell carries it.
    assert 'id="notifications-widget-card"' not in html
    assert "<!--FREEDA_NOTIFICATIONS-->" not in html
    assert "1 unread" in html
    # The demo rows are gone: the bell is driven by the store.
    assert 'notif-bell-row' in html
    # Each row carries its id so the bell can act on it.
    assert 'data-notif-id="n_' in html


def test_notification_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The widget's dismiss / read actions reach the store through the bridge."""
    import workspace
    from freeda_core import access, notifications as store

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    api = workspace.WorkspaceApi()

    first = store.add(access.OWNER_LOCAL, "Hello")
    deleted = api.notifications_delete(first["id"])
    assert deleted["ok"] is True and deleted["unread"] == 0
    assert store.items() == []

    second = store.add(access.OWNER_LOCAL, "Again")
    assert api.notifications_mark_read(second["id"])["unread"] == 0
    assert api.notifications_mark_all_read()["ok"] is True

    # The host page bridges the iframe's messages; the Home page posts them.
    page = improved.build_page()
    assert "msg.freeda !== 'notifications'" in page
    assert "bridgeCall('notifications_delete'" in page
    assert "bridgeCall('notifications_mark_all_read')" in page
    assert "notifyHost('delete'" in workspace._home_page()
    assert "notifyHost('read_all'" in workspace._home_page()


def test_home_header_bell_shows_unread_and_a_panel(improved, tmp_path, monkeypatch):
    """The header bell pairs a white unread bubble with a namespaced panel."""
    import workspace
    from freeda_core import access, notifications as store

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    store.add(access.OWNER_LOCAL, "Career briefing ready", "5 new matches",
              level="success", source="Career")

    html = workspace.WorkspaceApi().home_html()
    # The bell and its bubble sit beside "Connected".
    assert 'id="notifBellBtn"' in html
    assert 'id="notifBellBadge"' in html
    # Both markers were replaced: the bubble carries the count, the panel its label.
    assert "<!--FREEDA_NOTIF_BELL_BADGE-->" not in html
    assert "<!--FREEDA_NOTIF_BELL_ROWS-->" not in html
    assert "1 unread" in html
    # The panel rows are namespaced so they never collide with the widget's list.
    assert 'id="notifBellList"' in html
    assert 'notif-bell-row py-3' in html
    assert 'data-notif-id="n_' in html
    # The page's script drives the bell (open/close, read, delete, count).
    page = workspace._home_page()
    assert "getElementById('notifBellBtn')" in page
    assert "function syncBellState()" in page
    assert "function markEveryNotificationRead()" in page


def test_home_header_bell_is_empty_when_there_is_nothing(improved, tmp_path, monkeypatch):
    """With no notifications the bell renders no rows and an 'All read' label."""
    import workspace

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    html = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_NOTIF_BELL_ROWS-->" not in html
    assert 'notif-bell-row py-3' not in html
    assert "All read" in html


def test_home_html_renders_the_owner_reminders(improved, tmp_path, monkeypatch):
    import workspace
    from freeda_core import access, reminders as store

    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    store.add(access.OWNER_LOCAL, "Call the bank", 1_900_000_000)

    html = workspace.WorkspaceApi().home_html()
    assert "Call the bank" in html
    assert "<!--FREEDA_REMINDERS-->" not in html  # marker replaced
    assert 'data-reminder-id="r_' in html
    assert "1 due" in html


def test_reminder_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The Reminders widget's actions reach the store through the bridge."""
    import workspace
    from freeda_core import access, reminders as store

    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    api = workspace.WorkspaceApi()

    added = api.reminders_add("Standup", "")
    assert added["ok"] is True and added["due"] == 1
    rid = store.items()[0]["id"]
    assert api.reminders_done(rid)["due"] == 0
    assert api.reminders_undo(rid)["due"] == 1
    assert api.reminders_snooze(rid, 15)["ok"] is True
    assert api.reminders_delete(rid)["ok"] is True
    assert store.items() == []

    # The Home page posts reminder actions; the host bridges them.
    assert "notifyReminders(checkbox.checked ? 'done' : 'undo'" in workspace._home_page()
    assert "notifyReminders('snooze'" in workspace._home_page()
    page = improved.build_page()
    assert "msg.freeda !== 'reminders'" in page
    assert "bridgeCall('reminders_add'" in page
    assert "bridgeCall('reminders_snooze'" in page


def test_home_html_renders_the_task_planner(improved, tmp_path, monkeypatch):
    import workspace
    from freeda_core import access, tasks as store

    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    goal = store.add_goal(access.OWNER_LOCAL, "Ship v2", kind="product",
                          due=1_900_900_000)
    store.add(access.OWNER_LOCAL, "Review PR #93", assignee="freeda",
              goal=goal["id"], due=1_900_000_000, cadence="daily")

    html = workspace.WorkspaceApi().home_html()
    assert "Review PR #93" in html
    assert "Ship v2" in html
    for marker in ("FREEDA_TASKS_FREEDA", "FREEDA_TASKS_ME", "FREEDA_GOALS",
                   "FREEDA_TASKS_COUNT", "FREEDA_GOAL_OPTIONS"):
        assert "<!--" + marker + "-->" not in html  # every marker replaced
    assert 'data-task-id="t_' in html
    assert 'data-goal-id="g_' in html
    assert "Daily" in html  # the due tag falls back to the cadence


def test_task_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The tasks widget's actions reach the store through the bridge."""
    import workspace
    from freeda_core import access, tasks as store

    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    api = workspace.WorkspaceApi()

    added = api.tasks_add("Standup", "me", "daily", "", "")
    assert added["ok"] is True and added["open"] == 1
    tid = store.items()[0]["id"]
    assert store.items()[0]["cadence"] == "daily"

    assert api.tasks_done(tid)["ok"] is True      # daily rolls over, stays open
    assert store.items()[0]["status"] == "open"
    assert api.tasks_undo(tid)["ok"] is True
    assert api.tasks_assign(tid, "freeda")["freeda"] == 1
    assert api.tasks_delete(tid)["all"] == 0

    goal = api.tasks_goal_add("Ship v2", "product", "")
    assert goal["ok"] is True and goal["goals"] == 1
    gid = store.goals()[0]["id"]
    assert api.tasks_goal_delete(gid)["goals"] == 0

    # The Home page posts task actions; the host bridges them.
    home = workspace._home_page()
    assert "notifyTasks(checkbox.checked ? 'done' : 'undo'" in home
    assert "notifyTasks('add_goal'" in home
    assert "addTaskForm" in home and "addGoalForm" in home
    page = improved.build_page()
    assert "msg.freeda !== 'tasks'" in page
    assert "bridgeCall('tasks_add'" in page
    assert "bridgeCall('tasks_done'" in page
    assert "bridgeCall('tasks_goal_add'" in page


def test_home_html_renders_the_calendar_agenda(improved, tmp_path, monkeypatch):
    import time
    from datetime import datetime

    import workspace
    from freeda_core import access, calendar as store, reminders, tasks

    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))
    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    # Freeze the clock at 09:00 so the 12:00 event is always still ahead; an
    # ended event is now hidden from the widget.
    fixed = int(datetime(2026, 12, 16, 9, 0).timestamp())
    monkeypatch.setattr(time, "time", lambda: fixed)
    noon = store.day_bounds(fixed)[0] + 12 * 3600
    store.add(access.OWNER_LOCAL, "Architecture sync", noon, duration_minutes=30,
              location="Google Meet", notes="Agenda: review the PR")
    reminders.add(access.OWNER_LOCAL, "Call the bank", noon + 3600)
    tasks.add(access.OWNER_LOCAL, "Review PR", due=noon + 7200)

    html = workspace.WorkspaceApi().home_html()
    assert "Architecture sync" in html
    assert "Call the bank" in html and "Review PR" in html
    assert 'data-cal-kind="event"' in html
    assert 'data-cal-kind="reminder"' in html
    assert 'data-cal-kind="task"' in html
    assert "Prep Brief" in html                      # the event has notes
    assert "3 today" in html                         # the badge
    for marker in ("FREEDA_CALENDAR", "FREEDA_CALENDAR_BADGE", "FREEDA_CALENDAR_DATE"):
        assert "<!--" + marker + "-->" not in html


def test_calendar_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The calendar widget's add/delete reach the store through the bridge."""
    import time
    from datetime import datetime

    import workspace
    from freeda_core import access, calendar as store

    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))
    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    api = workspace.WorkspaceApi()
    noon = store.day_bounds(time.time())[0] + 12 * 3600
    iso = datetime.fromtimestamp(noon).isoformat()

    added = api.calendar_add("Standup", iso, 30, "Meet")
    assert added["ok"] is True and added["today"] == 1
    row = store.items()[0]
    assert row["title"] == "Standup" and row["end"] == noon + 1800
    assert row["location"] == "Meet"

    assert api.calendar_delete(row["id"])["today"] == 0

    # The Home page posts calendar actions; the host bridges them.
    home = workspace._home_page()
    assert "notifyCalendar('delete'" in home
    assert "notifyCalendar('add'" in home
    page = improved.build_page()
    assert "msg.freeda !== 'calendar'" in page
    assert "bridgeCall('calendar_add'" in page
    assert "bridgeCall('calendar_delete'" in page


def test_the_home_orb_is_the_mini_orb_card(improved):
    """The Home card mounts the launcher's own orb, not the old bespoke canvas."""
    import base64

    import mini_orb
    import workspace

    page = workspace.WorkspaceApi().home_html()
    assert 'id="homeOrbFrame"' in page
    assert 'id="homeOrbData"' in page
    assert "<!--FREEDA_HOME_ORB-->" not in page          # marker replaced
    assert "freedaOrbCanvas" not in page                 # old canvas gone
    assert "drawOrbFrame" not in page                    # old draw loop gone
    assert "<textarea" not in page                        # still display-only
    # The wrapper keeps its click action (the iframe ignores pointer events).
    assert "activateTurn(\"What's on my calendar?\", 'Freeda Assistant')" in page
    # The data attribute carries the mini orb's orb-only page, byte-exact.
    assert base64.b64decode(workspace._home_orb_page()).decode("utf-8") == \
        mini_orb.ORBCARD_PAGE
    assert workspace._home_orb_page() in page


def test_the_orb_card_role_is_orb_only_and_centred():
    import mini_orb

    page = mini_orb.ORBCARD_PAGE
    assert 'window.MINI_ROLE = "orbcard"' in page
    assert "body.orb-card { --orb: 100%; }" in page
    assert "body.orb-card #wrap { align-items: center; justify-content: center; }" in page
    # The launcher chrome is hidden in the card.
    assert "body.orb-card #panel" in page
    assert "#radial-track" in page and "#radial-apps" in page and "#link" in page
    assert "#name" in page
    # The glow is faded before the canvas boundary (its halo would be cut off).
    assert "body.orb-card #c" in page
    assert "mask-image: radial-gradient(circle at 50% 50%, #000 52%, transparent 86%)" in page


# ---------------------------------------------------------------------------
# Ihsan demo wiring (behind FREEDA_IHSAN_DEMO)
# ---------------------------------------------------------------------------
def test_home_html_has_no_demo_banner(improved, monkeypatch):
    import workspace

    monkeypatch.delenv("FREEDA_IHSAN_DEMO", raising=False)
    monkeypatch.delenv("FREEDA_IHSAN_DEMO_LIVE", raising=False)
    off = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_IHSAN_DEMO-->" not in off
    assert "ihsanDemoBanner" not in off

    monkeypatch.setenv("FREEDA_IHSAN_DEMO", "1")
    on = workspace.WorkspaceApi().home_html()
    assert "ihsanDemoBanner" not in on                     # the banner is gone
    assert "IHSAN_FUND_BODY" not in on                     # widgets render instead


def test_the_workspace_has_the_demo_dashboard_bridge(improved):
    import workspace

    assert hasattr(workspace.WorkspaceApi, "ihsan_demo_dashboard")
    page = improved.build_page()
    assert "msg.freeda !== 'ihsan_dashboard'" in page
    assert "bridgeCall('ihsan_demo_dashboard')" in page


def test_the_demo_dashboard_bridge_is_a_noop_when_off(improved, monkeypatch):
    import workspace

    monkeypatch.delenv("FREEDA_IHSAN_DEMO", raising=False)
    assert workspace.WorkspaceApi().ihsan_demo_dashboard()["ok"] is False


def test_the_mode_dropdown_reads_the_shared_config(improved):
    import context
    import workspace

    info = workspace.WorkspaceApi().modes_info()
    assert [m["id"] for m in info["modes"]] == ["chat", "plan", "work", "code"]
    assert info["modes"][1]["label"] == context.MODE_LABELS["plan"]   # "Brain Mode"
    assert info["models"] == list(context.MODELS)


def test_the_mode_selector_repaints_from_the_bridge(improved):
    js = improved._BRIDGE_JS
    assert "async function loadModes()" in js
    assert "bridgeCall('modes_info')" in js


def test_home_html_has_the_inbox_widget(improved):
    import workspace

    page = workspace.WorkspaceApi().home_html()
    assert 'id="email-inbox-card"' in page                  # the widget card is present
    assert "inboxDashboardFrame" not in page                # no embedded iframe
    assert "<!--FREEDA_INBOX_DASHBOARD-->" not in page


def test_home_inbox_columns_are_hidden_by_default(improved):
    """Folders, Categories and Filters start hidden; the pills start unpressed."""
    import workspace

    page = workspace._home_page()
    assert 'id="inbox-col-folders" class="hidden"' in page
    assert 'id="inbox-col-categories" class="hidden"' in page
    assert 'id="inbox-col-filters" class="hidden"' in page
    # The three toggles start in their off appearance and unpressed.
    assert page.count('aria-pressed="false"') == 3
    assert 'aria-pressed="true"' not in page
    # "Needs a reply" is never toggled off, so the widget always shows something.
    assert "Needs a reply" in page


def test_home_inbox_is_off_by_default(improved, monkeypatch):
    """With FREEDA_HOME_INBOX unset, the card keeps its demo body."""
    import workspace

    monkeypatch.delenv("FREEDA_HOME_INBOX", raising=False)
    page = workspace.WorkspaceApi().home_html()
    assert 'data-mode="demo"' in page
    assert "<!--FREEDA_INBOX" not in page          # every inbox marker was replaced
    assert 'id="email-inbox-card"' in page


def test_home_inbox_refresh_is_wired_through_the_host(improved):
    """The Home page posts an inbox refresh; the host bridges it to the API."""
    import workspace

    page = improved.build_page()
    assert "msg.freeda !== 'inbox'" in page
    assert "bridgeCall('inbox_refresh')" in page
    assert "notifyInbox('refresh')" in workspace._home_page()


def test_home_outlook_calendar_refresh_is_wired_through_the_host(improved):
    """The calendar widget posts an Outlook refresh; the host bridges it."""
    import workspace

    page = improved.build_page()
    assert "msg.freeda !== 'outlook_calendar'" in page
    assert "bridgeCall('outlook_calendar_refresh')" in page
    assert "outlook_calendar" in workspace._home_page()
    # The widget's refresh marker is always replaced on render.
    assert "<!--FREEDA_CALENDAR_REFRESH-->" not in workspace.WorkspaceApi().home_html()


def test_home_refreshes_one_widget_at_a_time(improved):
    """Home re-syncs per widget on a slow timer, only while it is on screen."""
    page = improved.build_page()
    assert "HOME_REFRESH_MS" in page
    assert "const HOME_REFRESH_MS = 3000" in page     # prompt enough for a new bell item
    assert "setInterval(refreshHomeIfVisible, HOME_REFRESH_MS)" in page
    # Gated: nothing happens when Home is hidden or the window is backgrounded.
    assert "view.style.display === 'none'" in page
    assert "document.hidden" in page
    # Refreshes through HomeSync (a per-widget merge), not a full iframe replace.
    assert "const HomeSync" in page
    assert "await HomeSync.sync();" in page
    assert "data-widget" in page
    # Catches up once when the window comes back into focus.
    assert "visibilitychange" in page
