"""Standalone PyWebView fragment for turn recovery's Extra actions block.

The component only renders the actions already approved by the backend. It does
not retry, continue, inspect, or mutate a turn itself. A host subscribes to the
``freeda:recovery-action`` DOM event and calls its validated PyWebView API.
"""
from __future__ import annotations

from html import escape
from typing import Any, Mapping


_ACTIONS = {
    "retry": ("Retry", "rotate-cw", "primary", True),
    "continue": ("Continue from here", "arrow-right", "secondary", True),
    "fresh_session": ("Continue in a fresh session", "layers-2", "secondary", True),
    "check_status": ("Check previous work", "refresh-cw", "secondary", False),
    "check_availability": ("Check availability", "refresh-cw", "secondary", False),
    "choose_model": ("Choose another model", "brain", "secondary", False),
    "open_settings": ("Open settings", "settings-2", "secondary", False),
    "retry_attachment": ("Try attachment again", "paperclip", "secondary", False),
    "remove_attachment": ("Remove attachment", "x", "quiet", False),
    "reload_history": ("Reload history", "rotate-cw", "secondary", False),
}

_ICONS = {
    "rotate-cw": '<path d="M20 7v5h-5"/><path d="M20 12a8 8 0 1 0 2 5.3"/>',
    "arrow-right": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "layers-2": '<path d="m12 2 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/>',
    "refresh-cw": '<path d="M20 7v5h-5"/><path d="M4 17v-5h5"/><path d="M5.6 9A7 7 0 0 1 18 6l2 6"/><path d="M18.4 15A7 7 0 0 1 6 18l-2-6"/>',
    "brain": '<path d="M12 18V5"/><path d="M15 13a4.2 4.2 0 0 0 0-8 5 5 0 0 0-9.6 1.5A4 4 0 0 0 6 14a3 3 0 0 0 6 1"/><path d="M9 13a3 3 0 0 1 3 3"/><path d="M12 5a3 3 0 0 1 3-3"/>',
    "settings-2": '<path d="M20 7h-9"/><path d="M14 17H5"/><circle cx="17" cy="17" r="3"/><circle cx="7" cy="7" r="3"/>',
    "paperclip": '<path d="m21.4 11.6-8.5 8.5a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5"/>',
    "x": '<path d="m18 6-12 12"/><path d="m6 6 12 12"/>',
}

_REQUIRES_STOPPED = {"retry", "continue", "fresh_session"}


def extra_actions_css() -> str:
    """Return self-contained glass-theme styles for the action block."""
    return """
    .freeda-extra-actions {
      --rea-blue: #75a8ff; --rea-cyan: #63d9f5; --rea-ink: #e8f0ff;
      color: var(--rea-ink); border: 1px solid rgba(111, 157, 255, .23);
      border-radius: 15px; padding: 14px 16px 15px;
      background: linear-gradient(125deg, rgba(31, 64, 126, .23), rgba(8, 18, 44, .57));
      box-shadow: inset 0 1px rgba(255,255,255,.035), 0 10px 32px rgba(0,0,0,.14);
      font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    .freeda-extra-actions__head { display:flex; align-items:center; gap:8px; margin-bottom:7px;
      color:#cfe0ff; font-size:12px; font-weight:650; letter-spacing:.07em; text-transform:uppercase; }
    .freeda-extra-actions__spark { width:7px; height:7px; border-radius:50%; background:var(--rea-cyan);
      box-shadow:0 0 12px rgba(99,217,245,.8); }
    .freeda-extra-actions__message { margin:0; color:rgba(221,232,255,.77); }
    .freeda-extra-actions__title { margin:0 0 4px; color:#e8f0ff; font-size:14px; font-weight:650; }
    .freeda-extra-actions__state { display:flex; align-items:center; gap:7px; margin-top:10px;
      color:#f4d998; font-size:12px; }
    .freeda-extra-actions__state--ready { color:#9fdce9; }
    .freeda-extra-actions__buttons { display:flex; flex-wrap:wrap; gap:9px; margin-top:13px; }
    .freeda-extra-actions__button { display:inline-flex; align-items:center; justify-content:center; gap:8px;
      min-height:39px; border-radius:11px; border:1px solid rgba(140,175,255,.24);
      padding:0 14px; color:#deebff; background:rgba(32,57,105,.55);
      font:600 13px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      cursor:pointer; transition:transform .16s ease, border-color .16s ease, background .16s ease,
        box-shadow .16s ease, opacity .16s ease; }
    .freeda-extra-actions__button:hover:not(:disabled) { transform:translateY(-1px);
      border-color:rgba(116,188,255,.65); background:rgba(45,79,145,.68); }
    .freeda-extra-actions__button:focus-visible { outline:2px solid #83ddf3; outline-offset:3px; }
    .freeda-extra-actions__button--primary { color:white; border-color:rgba(93,174,255,.58);
      background:linear-gradient(110deg,rgba(54,119,235,.86),rgba(63,93,211,.88));
      box-shadow:0 0 20px rgba(62,128,244,.18); }
    .freeda-extra-actions__button--quiet { color:rgba(214,226,255,.7); background:transparent; }
    .freeda-extra-actions__button:disabled { opacity:.43; cursor:not-allowed; }
    .freeda-extra-actions__icon { width:15px; height:15px; flex:none; }
    .freeda-extra-actions__details { margin-top:11px; color:rgba(181,199,233,.68); font-size:11px; }
    .freeda-extra-actions__details summary { width:max-content; cursor:pointer; color:rgba(157,190,255,.8); }
    .freeda-extra-actions__details ul { display:grid; grid-template-columns:max-content 1fr; gap:3px 10px;
      margin:9px 0 0; padding:0; list-style:none; }
    .freeda-extra-actions__details li { display:contents; }
    .freeda-extra-actions__details b { color:rgba(209,222,255,.56); font-weight:500; }
    @media (max-width:560px) {
      .freeda-extra-actions { padding:13px; }
      .freeda-extra-actions__buttons { display:grid; grid-template-columns:1fr; }
      .freeda-extra-actions__button { width:100%; }
    }
    @media (prefers-reduced-motion: reduce) {
      .freeda-extra-actions__button { transition:none; }
    }
    """


def _icon(name: str) -> str:
    paths = _ICONS.get(name, _ICONS["arrow-right"])
    return (f'<svg class="freeda-extra-actions__icon" viewBox="0 0 24 24" '
            f'fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>')


def _action_button(action: Mapping[str, Any], *, cleanup: str,
                   retry_after: int, default_turn_id: str = "") -> str:
    key = str(action.get("id") or "")
    meta = _ACTIONS.get(key)
    if not meta:
        return ""
    default_label, icon, variant, needs_stopped = meta
    label = escape(str(action.get("label") or default_label))
    disabled = bool(action.get("disabled"))
    if needs_stopped and cleanup != "confirmed_stopped":
        disabled = True
    if key == "retry" and retry_after > 0:
        disabled = True
    title = escape(str(action.get("hint") or ""), quote=True)
    attrs = f' title="{title}"' if title else ""
    disabled_attr = " disabled aria-disabled=\"true\"" if disabled else ""
    # A planned action often carries only id/label; fall back to the block's turn
    # id so the host's click gate, which requires a turn id, still accepts it.
    turn_id = escape(str(action.get("turn_id") or default_turn_id), quote=True)
    return (f'<button type="button" class="freeda-extra-actions__button '
            f'freeda-extra-actions__button--{variant}" data-recovery-action="{key}" '
            f'data-turn-id="{turn_id}"{attrs}{disabled_attr}>'
            f'{_icon(icon)}<span>{label}</span></button>')


def render_extra_actions(recovery: Mapping[str, Any]) -> str:
    """Render only the conditional Extra actions block.

    Expected keys are ``message``, ``cleanup`` (``pending`` or
    ``confirmed_stopped``), ``retry_after_seconds``, ``actions`` (a list of
    action mappings using the allowlisted IDs), and optional sanitized
    ``details`` (a mapping of label to value). Unknown actions and unknown
    fields are omitted. Buttons dispatch a DOM event; the host must validate the
    request with its backend and must not treat this HTML as authorization.
    """
    cleanup = str(recovery.get("cleanup") or "unknown")
    try:
        retry_after = max(0, int(recovery.get("retry_after_seconds") or 0))
    except (TypeError, ValueError):
        retry_after = 0
    title = escape(str(recovery.get("title") or "Choose what Freeda should do next."))
    message = escape(str(recovery.get("message") or ""))
    raw_turn_id = str(recovery.get("turn_id") or "")
    turn_id = escape(raw_turn_id, quote=True)
    actions = recovery.get("actions")
    if not isinstance(actions, (list, tuple)):
        actions = []
    buttons = "".join(
        _action_button(a, cleanup=cleanup, retry_after=retry_after,
                       default_turn_id=raw_turn_id)
        for a in actions if isinstance(a, Mapping))

    state_html = ""
    if cleanup == "pending":
        state_html = ('<div class="freeda-extra-actions__state" role="status">'
                      '<span class="freeda-extra-actions__spark"></span>'
                      'Checking that previous work has stopped</div>')
    elif cleanup == "confirmed_stopped":
        state_html = ('<div class="freeda-extra-actions__state freeda-extra-actions__state--ready" '
                      'role="status"><span class="freeda-extra-actions__spark"></span>'
                      'Previous work is stopped</div>')
    elif cleanup not in {"pending", "confirmed_stopped"} and any(
            isinstance(a, Mapping) and str(a.get("id") or "") == "check_status"
            for a in actions):
        state_html = ('<div class="freeda-extra-actions__state" role="status">'
                      '<span class="freeda-extra-actions__spark"></span>'
                      'Previous work is not confirmed stopped; retry and continue are paused</div>')
    elif any(str(a.get("id") or "") in _REQUIRES_STOPPED for a in actions
             if isinstance(a, Mapping)):
        state_html = ('<div class="freeda-extra-actions__state" role="status">'
                      '<span class="freeda-extra-actions__spark"></span>'
                      'Retry and continue wait until Freeda verifies the previous work</div>')
    if retry_after:
        minutes, seconds = divmod(retry_after, 60)
        wait_text = (f"{minutes} minute{'s' if minutes != 1 else ''}" if minutes
                     else f"{seconds} second{'s' if seconds != 1 else ''}")
        state_html += (f'<div class="freeda-extra-actions__state" role="status">'
                       f'<span class="freeda-extra-actions__spark"></span>'
                       f'Retry available in {wait_text}</div>')

    details = recovery.get("details")
    details_html = ""
    if isinstance(details, Mapping) and details:
        rows = "".join(
            '<li><b>' + escape(str(k)) + '</b><span>' + escape(str(v)) + '</span></li>'
            for k, v in details.items()
        )
        details_html = ('<details class="freeda-extra-actions__details">'
                        '<summary>More details</summary><ul>' + rows + '</ul></details>')

    return (f'<section class="freeda-extra-actions" aria-label="Extra actions" '
            f'data-turn-id="{turn_id}"><div class="freeda-extra-actions__head">'
            '<span class="freeda-extra-actions__spark"></span>Next steps</div>'
            f'<h3 class="freeda-extra-actions__title">{title}</h3>'
            f'<p class="freeda-extra-actions__message">{message}</p>'
            f'{state_html}{("<div class=\"freeda-extra-actions__buttons\">" + buttons + "</div>") if buttons else ""}'
            f'{details_html}</section>')


def recovery_action_script() -> str:
    """Return a small delegated listener that emits host-consumable events."""
    return """
    document.addEventListener('click', function (event) {
      const button = event.target.closest('[data-recovery-action]');
      if (!button || button.disabled) return;
      window.dispatchEvent(new CustomEvent('freeda:recovery-action', {detail: {
        action: button.dataset.recoveryAction,
        turnId: button.dataset.turnId || ''
      }}));
    });
    """


def render_preview_document(scenario: str = "timeout") -> str:
    """Build a standalone browser preview for the component's supported states."""
    scenarios: dict[str, tuple[str, dict[str, Any]]] = {
        "timeout": ("Timeout · checking", {
            "turn_id": "turn-demo-1042", "cleanup": "pending",
            "message": "Freeda stopped receiving a response after 600 seconds. The previous task may still be running, so retry and continue are paused until it is checked.",
            "actions": [
                {"id": "check_status", "label": "Check previous work", "turn_id": "turn-demo-1042"},
                {"id": "retry", "turn_id": "turn-demo-1042"},
                {"id": "continue", "turn_id": "turn-demo-1042"},
            ],
            "details": {"Type": "Request timeout", "Status": "Checking process cleanup"},
        }),
        "safe-timeout": ("Timeout · verified stopped", {
            "turn_id": "turn-demo-1043", "cleanup": "confirmed_stopped",
            "message": "The previous task has stopped. You can retry the original prompt or continue from the saved progress.",
            "actions": [
                {"id": "retry", "turn_id": "turn-demo-1043"},
                {"id": "continue", "turn_id": "turn-demo-1043"},
            ],
            "details": {"Type": "Request timeout", "Previous process": "Stopped"},
        }),
        "quota": ("Quota · reset known", {
            "turn_id": "turn-demo-1044", "cleanup": "confirmed_stopped",
            "message": "All configured routes are out of free allowance right now. The next known reset is in about 3 hours.",
            "actions": [
                {"id": "check_availability", "turn_id": "turn-demo-1044"},
                {"id": "choose_model", "turn_id": "turn-demo-1044"},
            ],
            "details": {"Type": "Quota exhausted", "Next reset": "In about 3 hours"},
        }),
        "rate-limit": ("Rate limit · wait", {
            "turn_id": "turn-demo-1047", "cleanup": "confirmed_stopped",
            "retry_after_seconds": 125,
            "message": "The provider asked Freeda to wait before trying again.",
            "actions": [
                {"id": "retry", "turn_id": "turn-demo-1047"},
                {"id": "check_availability", "turn_id": "turn-demo-1047"},
            ],
            "details": {"Type": "Rate limited", "Retry after": "About 2 minutes"},
        }),
        "context": ("Context · fresh session", {
            "turn_id": "turn-demo-1045", "cleanup": "confirmed_stopped",
            "message": "This conversation no longer fits in the model's context window. The existing transcript will remain available.",
            "actions": [
                {"id": "fresh_session", "turn_id": "turn-demo-1045"},
                {"id": "retry", "label": "Retry with a shorter prompt", "turn_id": "turn-demo-1045"},
            ],
            "details": {"Type": "Context limit", "Original session": "Preserved"},
        }),
        "approval": ("Approval · waiting", {
            "turn_id": "turn-demo-1046", "cleanup": "pending",
            "message": "Freeda is waiting for approval before running the requested action. This is not a failed turn.",
            "actions": [{"id": "check_status", "label": "Refresh status", "turn_id": "turn-demo-1046"}],
            "details": {"Type": "Waiting for approval", "Turn state": "Still active"},
        }),
    }
    title, recovery = scenarios.get(scenario, scenarios["timeout"])
    content = render_extra_actions(recovery)
    links = " ".join(
        f'<a class="scenario{" active" if key == scenario else ""}" href="?scenario={key}">{escape(label)}</a>'
        for key, (label, _) in scenarios.items()
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Freeda · Recovery actions preview</title><style>
*{{box-sizing:border-box}} body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:28px;
 background:radial-gradient(ellipse at 50% 32%,#122952 0,#07132c 44%,#040a19 100%);color:#e8f0ff;
 font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
.preview{{width:min(710px,100%)}} .brand{{display:flex;align-items:center;gap:11px;margin:0 0 20px 2px;color:#cfe6ff;font-size:15px;font-weight:650;letter-spacing:.04em}}
.orb{{width:28px;height:28px;border:1px solid rgba(86,202,255,.75);border-radius:50%;box-shadow:0 0 20px rgba(40,145,255,.5),inset 0 0 12px rgba(39,154,255,.35);background:radial-gradient(circle,#59d5ff 0,#1168cd 21%,transparent 67%)}}
.context{{padding:17px 19px;margin-bottom:11px;border-radius:16px;border:1px solid rgba(124,159,238,.18);background:rgba(12,25,55,.58);backdrop-filter:blur(18px)}}
.eyebrow{{color:#8da8df;font-size:11px;text-transform:uppercase;letter-spacing:.09em}} h1{{margin:5px 0 8px;font-size:18px;font-weight:620}} .context p{{margin:0;color:#a8b8d8;font-size:13px}}
.scenario-nav{{display:flex;gap:7px;flex-wrap:wrap;margin:0 0 18px}} .scenario{{text-decoration:none;color:#9fb9e8;border:1px solid rgba(111,157,255,.18);background:rgba(9,19,42,.6);padding:6px 10px;border-radius:999px;font-size:11px}}
.scenario.active{{color:#dff8ff;border-color:rgba(99,217,245,.45);background:rgba(53,119,176,.22)}}
{extra_actions_css()}
.host-note{{margin:12px 2px;color:rgba(167,188,224,.56);font-size:11px}}
</style></head><body><main class="preview"><div class="brand"><span class="orb"></span>Freeda <span style="opacity:.55;font-weight:450">· recovery actions concept</span></div>
<nav class="scenario-nav" aria-label="Preview scenarios">{links}</nav>
<section class="context"><div class="eyebrow">Example turn · {escape(title)}</div><h1>Request didn’t finish</h1><p>The rest of the conversation stays as-is. This is only the action area that would appear beneath the turn’s error or interruption message.</p></section>
{content}<p class="host-note">Concept preview · actions emit events only; no request is sent and no turn state changes.</p></main>
<script>{recovery_action_script()}
window.addEventListener('freeda:recovery-action', e => {{ console.info('Preview only:', e.detail.action); }});
</script></body></html>"""
