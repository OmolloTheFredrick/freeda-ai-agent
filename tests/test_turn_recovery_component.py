from __future__ import annotations

from freeda_app.runtime.turn_recovery_component import recovery_action_script, render_extra_actions


def test_pending_cleanup_disables_retry_and_continue_but_keeps_status_action():
    html = render_extra_actions({
        "turn_id": "t-1",
        "cleanup": "pending",
        "actions": [
            {"id": "check_status", "turn_id": "t-1"},
            {"id": "retry", "turn_id": "t-1"},
            {"id": "continue", "turn_id": "t-1"},
        ],
    })

    assert 'data-recovery-action="check_status"' in html
    assert 'data-recovery-action="retry"' in html
    assert 'data-recovery-action="continue"' in html
    assert html.count('disabled aria-disabled="true"') == 2
    assert "Checking that previous work has stopped" in html


def test_confirmed_cleanup_enables_retry_and_continue():
    html = render_extra_actions({
        "turn_id": "t-2",
        "cleanup": "confirmed_stopped",
        "actions": [
            {"id": "retry", "turn_id": "t-2"},
            {"id": "continue", "turn_id": "t-2"},
        ],
    })

    assert 'data-recovery-action="retry"' in html
    assert 'data-recovery-action="continue"' in html
    assert "disabled" not in html
    assert "Previous work is stopped" in html


def test_retry_after_disables_retry_and_explains_wait():
    html = render_extra_actions({
        "cleanup": "confirmed_stopped",
        "retry_after_seconds": 125,
        "actions": [{"id": "retry"}, {"id": "check_availability"}],
    })

    retry = html.split('data-recovery-action="retry"', 1)[1].split(">", 1)[0]
    availability = html.split('data-recovery-action="check_availability"', 1)[1].split(">", 1)[0]
    assert "disabled" in retry
    assert "disabled" not in availability
    assert "Retry available in 2 minutes" in html


def test_unknown_actions_are_ignored_and_content_is_escaped():
    html = render_extra_actions({
        "cleanup": "confirmed_stopped",
        "message": "<script>alert(1)</script>",
        "actions": [{"id": "run_shell", "label": "unsafe"}],
        "details": {"Type": "<img src=x onerror=alert(1)>"},
    })

    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "data-recovery-action" not in html
    assert "<script>alert(1)</script>" not in html


def test_host_event_payload_is_scoped_to_action_and_turn_id():
    script = recovery_action_script()

    assert "freeda:recovery-action" in script
    assert "button.dataset.recoveryAction" in script
    assert "button.dataset.turnId" in script
    assert "if (!button || button.disabled) return" in script


def test_unknown_cleanup_keeps_retry_disabled_and_explains_status_only_flow():
    html = render_extra_actions({
        "turn_id": "t-unknown",
        "cleanup": "unknown",
        "title": "Freeda stopped unexpectedly",
        "actions": [{"id": "check_status"}, {"id": "retry"}],
    })

    retry = html.split('data-recovery-action="retry"', 1)[1].split(">", 1)[0]
    assert "disabled" in retry
    assert "Previous work is not confirmed stopped" in html
    assert "Freeda stopped unexpectedly" in html


def test_planned_actions_inherit_the_block_turn_id():
    # planned_actions() sends only id/label. Every button must still carry the
    # block's turn id, or the host's click gate drops the request as turn-less.
    html = render_extra_actions({
        "turn_id": "t-inherit",
        "cleanup": "confirmed_stopped",
        "actions": [
            {"id": "check_status", "label": "Refresh status"},
            {"id": "continue", "label": "Continue from here"},
            {"id": "retry", "label": "Retry"},
        ],
    })

    buttons = html.split("data-recovery-action=")[1:]
    assert buttons, "expected action buttons"
    for chunk in buttons:
        assert 'data-turn-id="t-inherit"' in chunk.split(">", 1)[0]
