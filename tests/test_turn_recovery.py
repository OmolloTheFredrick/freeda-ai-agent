from __future__ import annotations

import os

from freeda_app.runtime import live_turn
from freeda_app.runtime import turn_recovery


def test_recovery_ui_is_off_by_default(monkeypatch):
    monkeypatch.delenv("FREEDA_TURN_RECOVERY_UI", raising=False)
    assert not turn_recovery.enabled()


def test_classifier_maps_failure_to_sanitized_status_only_actions():
    raw_error = "APIError: request timed out after 600s; api_key=secret-value"
    result = turn_recovery.classify_failure(raw_error, "code")

    assert result["schema"] == 1
    assert result["category"] == "timeout"
    assert result["cleanup"] == "unknown"
    assert result["actions"] == [{"id": "check_status", "label": "Refresh status"}]
    assert result["cleanup_ack"] == {"scope": "local_request_handler", "state": "exited"}
    assert result["details"]["Previous work"] == "Not confirmed stopped"
    assert "secret-value" not in repr(result)
    assert raw_error not in repr(result)


def test_classifier_covers_common_terminal_categories():
    cases = {
        "all quota exhausted": "quota_exhausted",
        "HTTP 429 rate limit": "rate_limited",
        "maximum context exceeded": "context_limit",
        "401 unauthorized": "authentication",
        "connection error": "network",
        "model not found": "model_unavailable",
        "unexpected local error": "unknown",
    }
    for error, category in cases.items():
        assert turn_recovery.classify_failure(error)["category"] == category


def test_classifier_keeps_every_mobile_mode_and_never_claims_process_cleanup():
    for mode in ("chat", "plan", "work", "research", "review", "voice", "guest", "code"):
        result = turn_recovery.classify_failure("request timed out", mode)
        assert result["details"]["Mode"].lower() == mode
        assert result["cleanup"] == "unknown"
        assert result["cleanup_ack"]["state"] == "exited"
        assert [action["id"] for action in result["actions"]] == ["check_status"]


def test_after_status_enables_starters_only_for_a_stopped_turn():
    base = turn_recovery.classify_failure("request timed out", "code")

    stopped = turn_recovery.after_status(base, stopped=True)
    assert stopped["cleanup"] == "confirmed_stopped"
    assert [a["id"] for a in stopped["actions"]] == ["check_status", "continue", "retry"]
    assert stopped["details"]["Previous work"] == "Stopped"

    unknown = turn_recovery.after_status(base, stopped=False)
    assert unknown["cleanup"] == "unknown"
    assert [a["id"] for a in unknown["actions"]] == ["check_status"]

    active = turn_recovery.after_status(base, stopped=True, active=True)
    assert active["cleanup"] == "pending"
    assert [a["id"] for a in active["actions"]] == ["check_status"]
    assert active["details"]["Previous work"] == "Still running"


def test_planned_actions_match_the_category():
    assert [a["id"] for a in turn_recovery.planned_actions("timeout")] == [
        "check_status", "continue", "retry"]
    assert [a["id"] for a in turn_recovery.planned_actions("context_limit")] == [
        "fresh_session", "retry"]
    assert [a["id"] for a in turn_recovery.planned_actions("authentication")] == [
        "choose_model", "open_settings"]


def test_terminal_error_snapshot_contains_recovery_only_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.delenv("FREEDA_TURN_RECOVERY_UI", raising=False)
    turn_id = live_turn.begin("request", "desktop", "code", session="session-a")
    live_turn.finish(turn_id, "error", error="request timed out")
    snapshot = live_turn.snapshot(None, "session-a")
    assert "recovery" not in snapshot

    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("request two", "desktop", "code", session="session-a")
    live_turn.finish(turn_id, "error", error="request timed out")
    snapshot = live_turn.snapshot(None, "session-a")

    assert snapshot["recovery"]["category"] == "timeout"
    assert snapshot["recovery"]["cleanup"] == "unknown"
    assert snapshot["recovery"]["actions"] == [
        {"id": "check_status", "label": "Refresh status"}]
    assert snapshot["recovery"]["cleanup_ack"] == {
        "scope": "local_request_handler", "state": "exited"}


def test_recovery_is_not_attached_to_stopped_or_successful_turns(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    stopped = live_turn.begin("stopped", "desktop", "chat", session="session-b")
    live_turn.finish(stopped, "stopped", error="user stopped")
    assert "recovery" not in live_turn.snapshot(None, "session-b")
    complete = live_turn.begin("complete", "desktop", "chat", session="session-b")
    live_turn.finish(complete, "complete", reply="done")
    assert "recovery" not in live_turn.snapshot(None, "session-b")


def _api_for(session: str = "session-c"):
    """A WorkspaceApi with only the state recovery touches, and no live turn."""
    import threading

    from freeda_app.surfaces import workspace

    api = object.__new__(workspace.WorkspaceApi)
    api._live_view_session = lambda: session
    api._lock = threading.Lock()
    api._active = False
    api._recovered = set()
    api._turn_running = lambda: False
    api.asked = []
    api.ask = lambda text, mode: api.asked.append((text, mode))
    return api


def test_workspace_exposes_only_sanitized_status_panel_and_planned_actions(
        tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("private prompt", "desktop", "code", session="session-c")
    live_turn.finish(turn_id, "error", error="APIError: request timed out; token=do-not-display")

    api = _api_for()
    card = api.turn_recovery_html(turn_id)

    assert "freeda-extra-actions" in card["html"]
    assert "do-not-display" not in card["html"]
    # Continue is offered but greyed until a status check confirms the turn.
    assert 'data-recovery-action="continue"' in card["html"]
    assert "disabled aria-disabled=\"true\"" in card["html"]
    assert "Refresh status" in card["html"]


def test_status_check_enables_continue_after_a_finished_turn(tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("request", "desktop", "code", session="session-c")
    live_turn.finish(turn_id, "error", error="APIError: request timed out after 600s")

    api = _api_for()
    refreshed = api.turn_recovery_action(turn_id, "check_status")

    assert refreshed["ok"] is True
    assert refreshed["cleanup"] == "confirmed_stopped"
    assert "Previous work is stopped" in refreshed["html"]
    continue_btn = refreshed["html"].split('data-recovery-action="continue"', 1)[1].split(">", 1)[0]
    assert "disabled" not in continue_btn
    assert api.asked == []


def test_continue_starts_the_turn_once_in_the_failed_turns_mode(tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("request", "desktop", "code", session="session-c")
    live_turn.finish(turn_id, "error", error="request timed out")

    api = _api_for()
    started = api.turn_recovery_action(turn_id, "continue")

    assert started["ok"] is True and started["started"] is True
    assert started["mode"] == "code"
    assert len(api.asked) == 1
    text, mode = api.asked[0]
    assert mode == "code"
    assert "Continue the interrupted turn" in text
    assert "inspect what actually completed" in text
    assert "Original user request" in text

    again = api.turn_recovery_action(turn_id, "continue")
    assert again["ok"] is False
    assert "already" in again["message"]
    assert len(api.asked) == 1


def test_continue_refuses_while_a_turn_is_active(tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("request", "desktop", "code", session="session-c")
    live_turn.finish(turn_id, "error", error="request timed out")

    api = _api_for()
    api._turn_running = lambda: True
    refused = api.turn_recovery_action(turn_id, "continue")

    assert refused["ok"] is False
    assert "still finishing" in refused["message"]
    assert api.asked == []


def test_retry_reuses_the_saved_prompt_and_needs_one(tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("draw the plan", "desktop", "plan", session="session-d")
    live_turn.finish(turn_id, "error", error="connection error")

    api = _api_for("session-d")
    started = api.turn_recovery_action(turn_id, "retry")

    assert started["ok"] is True
    assert api.asked == [("draw the plan", "plan")]


def test_status_check_reports_a_running_turn_without_enabling_anything(
        tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("request", "desktop", "code", session="session-e")

    api = _api_for("session-e")
    refreshed = api.turn_recovery_action(turn_id, "check_status")

    assert refreshed["ok"] is True
    assert refreshed["cleanup"] == "pending"
    assert "Still running" in refreshed["html"]
    assert 'data-recovery-action="continue"' not in refreshed["html"]


def test_recovery_actions_are_refused_when_the_ui_is_off(tmp_path, monkeypatch):
    from freeda_app.runtime import live_turn

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.delenv("FREEDA_TURN_RECOVERY_UI", raising=False)
    turn_id = live_turn.begin("request", "desktop", "code", session="session-f")
    live_turn.finish(turn_id, "error", error="request timed out")

    api = _api_for("session-f")
    assert api.turn_recovery_action(turn_id, "continue")["ok"] is False
    assert api.asked == []


def test_recovery_page_injection_is_off_by_default(monkeypatch):
    from freeda_app.surfaces import workspace

    source = "<style>base</style><body>body</body>"
    monkeypatch.delenv("FREEDA_TURN_RECOVERY_UI", raising=False)
    assert workspace._enable_turn_recovery_page(source) == source

    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    enabled = workspace._enable_turn_recovery_page(source)
    assert ".freeda-extra-actions" in enabled
    assert "FREEDA_TURN_RECOVERY_ENABLED = true" in enabled
    assert "turn_recovery_action" in enabled


def test_recovery_handler_keeps_workspace_app_script_last(monkeypatch):
    import re
    from freeda_app.surfaces import workspace

    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    source = "<body><script>function appMain() {}</script></body>"

    enabled = workspace._enable_turn_recovery_page(source)
    scripts = re.findall(r"<script>(.*?)</script>", enabled, re.S)

    assert len(scripts) == 2
    assert "freeda:recovery-action" in scripts[0]
    assert "function appMain()" in scripts[-1]


def test_standalone_workspace_loads_the_env_file(tmp_path, monkeypatch):
    """A standalone window reads ``.env`` itself, not a stale inherited env.

    The workspace is spawned as a child of a long-lived parent, so ``apps.py``
    hands it that parent's environment. Loading ``.env`` here is what makes
    ``FREEDA_TURN_RECOVERY_UI`` in the file take effect without also exporting it.
    """
    from freeda_app.surfaces import workspace

    monkeypatch.delenv("FREEDA_TURN_RECOVERY_UI", raising=False)
    env_file = tmp_path / ".env"

    env_file.write_text("FREEDA_TURN_RECOVERY_UI=1\n", encoding="utf-8")
    workspace.load_env(env_file)
    try:
        assert turn_recovery.enabled()
    finally:
        os.environ.pop("FREEDA_TURN_RECOVERY_UI", None)

    env_file.write_text("# flag deliberately absent\n", encoding="utf-8")
    workspace.load_env(env_file)
    assert not turn_recovery.enabled()


def test_restart_wait_includes_an_in_process_assistant_turn(monkeypatch):
    """A restart must wait for any assistant turn, not only this window's own.

    The orb and other in-process surfaces use ``assistant``'s busy flag without
    setting ``WorkspaceApi._active``. Waiting on ``_active`` alone let a restart
    cut one of those turns and reopen the chat on its narration.
    """
    import threading

    from freeda_app.surfaces import workspace

    api = object.__new__(workspace.WorkspaceApi)
    api._lock = threading.Lock()
    api._live_lock = threading.Lock()
    api._active = False
    api._live_turn_id = ""

    monkeypatch.setattr(workspace.WorkspaceApi, "_assistant_busy",
                        staticmethod(lambda: True))
    assert api._restart_busy() is True

    monkeypatch.setattr(workspace.WorkspaceApi, "_assistant_busy",
                        staticmethod(lambda: False))
    assert api._restart_busy() is False
