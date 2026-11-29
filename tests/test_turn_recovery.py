from __future__ import annotations

import os

import live_turn
import turn_recovery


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


def test_workspace_exposes_only_sanitized_status_panel_and_read_only_action(
        tmp_path, monkeypatch):
    import workspace

    monkeypatch.setenv("FREEDA_LIVE_TURN_FILE", str(tmp_path / "live_turn.json"))
    monkeypatch.setenv("FREEDA_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("FREEDA_TURN_RECOVERY_UI", "1")
    turn_id = live_turn.begin("private prompt", "desktop", "code", session="session-c")
    live_turn.finish(turn_id, "error", error="APIError: request timed out; token=do-not-display")

    api = object.__new__(workspace.WorkspaceApi)
    api._live_view_session = lambda: "session-c"
    card = api.turn_recovery_html(turn_id)

    assert "freeda-extra-actions" in card["html"]
    assert "do-not-display" not in card["html"]
    assert 'data-recovery-action="retry"' not in card["html"]
    assert "Refresh status" in card["html"]
    assert api.turn_recovery_action(turn_id, "retry")["ok"] is False
    refreshed = api.turn_recovery_action(turn_id, "check_status")
    assert refreshed["ok"] is True
    assert "not enabled" in refreshed["message"]


def test_recovery_page_injection_is_off_by_default(monkeypatch):
    import workspace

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
    import workspace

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
    import workspace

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
