# Turn recovery Extra actions component

- Date: 2026-11-29
- Status: standalone UI component preview; not wired to live turns
- Files: `turn_recovery_component.py`, `preview_turn_recovery.py`
- Related: `TURN_FAILURE_RECOVERY_PLAN.md`, decisions 0116–0117

## What this component is

`turn_recovery_component.py` renders only the **Next steps / Extra actions**
block that could be placed below an existing turn error or interruption card.
It uses Freeda's blue glass style, accessible buttons, focus indication, a
mobile-width layout, and an optional expandable details list.

The component does not classify exceptions, call a model, retry a turn, continue
a turn, or change session state. It displays a backend-approved list of actions
and emits a `freeda:recovery-action` browser event when an enabled button is
clicked. A future PyWebView host must validate the turn and action in Python
before calling its recovery API. The event and HTML are not authorization.

## Preview

From the repository root:

```sh
.venv/bin/python preview_turn_recovery.py
```

Open `http://127.0.0.1:8765`. The preview uses synthetic turn IDs and no
credentials. Stop it with Ctrl+C. Its buttons only emit a console event and do
not send or change anything.

Available sample states:

- `?scenario=timeout`: previous work has not yet been confirmed stopped, so
  Retry and Continue are disabled while **Check previous work** remains
  available.
- `?scenario=safe-timeout`: cleanup is confirmed; Retry and Continue are both
  enabled.
- `?scenario=quota`: offers availability refresh and model choice rather than
  resubmitting against known exhausted quota.
- `?scenario=rate-limit`: Retry is disabled while its retry-after delay remains.
- `?scenario=context`: offers a fresh-session continuation or a shorter retry.
- `?scenario=approval`: shows a status refresh only; an approval wait is not a
  failed turn.

## Import and embed

The standalone component can be imported without starting PyWebView:

```python
from turn_recovery_component import (
    extra_actions_css,
    recovery_action_script,
    render_extra_actions,
)

fragment = render_extra_actions({
    "turn_id": "turn-123",
    "cleanup": "confirmed_stopped",
    "message": "The previous task has stopped. Choose what Freeda should do next.",
    "actions": [
        {"id": "retry", "turn_id": "turn-123"},
        {"id": "continue", "turn_id": "turn-123"},
    ],
    "details": {"Type": "Request timeout", "Previous process": "Stopped"},
})
```

For PyWebView, add `extra_actions_css()` once to the page's `<style>` block,
place `fragment` below the existing error/progress content, and add
`recovery_action_script()` once to the page script. In the host page, listen for
the event and call a Python API only after validating the action against the
current session, turn status, cleanup state, caller, and idempotency key. That
backend handler is intentionally not part of this component yet.

Only these action IDs render: `retry`, `continue`, `fresh_session`,
`check_status`, `check_availability`, `choose_model`, `open_settings`,
`retry_attachment`, `remove_attachment`, and `reload_history`. Unknown IDs are
ignored. Retry, Continue, and fresh-session actions are forcibly disabled unless
`cleanup` is `confirmed_stopped`. The backend must enforce the same rule.

All visible text is HTML-escaped. Pass only sanitized, user-safe details; do not
include raw provider responses, command arguments, credentials, or local secret
paths.

## How to test it safely

1. Start the preview and open each `scenario` link. Confirm the action set
   changes with the state and unsafe actions stay disabled.
2. Resize to a narrow phone-like window. Buttons should stack full-width; at
   desktop width they should sit horizontally when space allows.
3. Click an enabled preview action. It should only dispatch the
   `freeda:recovery-action` event; no `freeda` API, model, tool, or live turn is
   contacted.
4. Import `render_extra_actions` in a local Python shell and supply an unknown
   action id or markup-like message. Unknown actions should disappear and
   message/details text should render as text, not HTML.
5. For future integration tests, assert action visibility/disabled state for
   `cleanup=pending` versus `confirmed_stopped`, `retry_after_seconds`, allowed
   action IDs, and event payload `(action, turn_id)`. Test backend rejection of
   stale turns and duplicate attempts separately.

No live desktop workspace or mobile bridge should be restarted for this
standalone preview; neither imports this module yet.
