"""Sanitized recovery guidance for terminal turn failures.

The block renders in two steps. A failed turn shows the actions its category can
offer, with Continue and Retry greyed out; a status check then re-renders it with
those buttons enabled only once no work is running. Only the host starts a turn,
and only after it has re-validated the turn, its session and the busy state.
Enable the shared desktop and mobile presentation with
``FREEDA_TURN_RECOVERY_UI=1``.
"""
from __future__ import annotations

import os
from typing import Any, Mapping


def enabled() -> bool:
    """Whether the optional desktop/mobile recovery block is enabled (default off)."""
    return os.environ.get("FREEDA_TURN_RECOVERY_UI", "0").strip() == "1"


def classify_failure(error: Any, mode: str = "chat") -> dict[str, Any]:
    """Return a user-safe category and planned actions for a terminal error.

    The original exception remains in the existing error field for support and
    compatibility. This structured object contains only a stable category and
    plain-language guidance; raw provider text is never copied into it.
    """
    text = str(error or "").lower()
    if "process running it exited" in text:
        category = "interrupted"
        title = "Freeda's process stopped during this turn"
        message = ("The app or bridge running this turn exited before it finished. "
                   "Freeda kept the partial progress and has not repeated the request.")
    elif any(term in text for term in ("timeout", "timed out", "deadline exceeded")):
        category = "timeout"
        title = "Freeda stopped receiving a response"
        message = ("The request timed out. The service may have received it, so "
                   "Freeda kept the partial progress and has not retried it.")
    elif any(term in text for term in ("quota", "usage limit", "allowance exhausted", "insufficient balance")):
        category = "quota_exhausted"
        title = "No available usage right now"
        message = ("The available model routes could not complete this request. "
                   "Freeda kept the partial progress and has not retried it.")
    elif any(term in text for term in ("rate limit", "rate_limit", "too many requests", "http 429")):
        category = "rate_limited"
        title = "The service asked Freeda to wait"
        message = "The request was rate limited. Freeda kept the partial progress and did not retry."
    elif any(term in text for term in ("context length", "context window", "maximum context", "too many tokens")):
        category = "context_limit"
        title = "This conversation is too long for the current request"
        message = "The saved conversation is unchanged. Start a fresh session or shorten the request."
    elif any(term in text for term in ("unauthorized", "authentication", "invalid api key", "forbidden")):
        category = "authentication"
        title = "Freeda could not access the selected service"
        message = "Check the service account or permissions, then send a new request when ready."
    elif any(term in text for term in ("connection error", "connection refused", "network", "connecterror")):
        category = "network"
        title = "Freeda could not reach the service"
        message = "Check the connection and service status. Freeda kept the partial progress."
    elif any(term in text for term in ("model not found", "model unavailable", "unknown model")):
        category = "model_unavailable"
        title = "The selected model is unavailable"
        message = "Choose an available model before sending the request again."
    else:
        category = "unknown"
        title = "Freeda could not finish this turn"
        message = ("The reason is unclear. Freeda preserved the partial progress and "
                   "has not repeated the request.")

    # `mode` is included only as a safe category hint; the actions a category
    # offers come from ``planned_actions`` and are gated on cleanup, not mode.
    safe_mode = str(mode or "chat").strip().lower()
    if safe_mode not in {"chat", "plan", "work", "code", "research", "review", "voice", "guest"}:
        safe_mode = "chat"
    return {
        "schema": 1,
        "category": category,
        "title": title,
        "message": message,
        "cleanup": "unknown",
        "cleanup_ack": {"scope": "local_request_handler", "state": "exited"},
        "actions": [{"id": "check_status", "label": "Refresh status"}],
        "details": {"Category": category.replace("_", " ").title(),
                    "Mode": safe_mode.title(),
                    "Local handler": "Exited",
                    "Previous work": "Not confirmed stopped"},
    }


# Every action a category can eventually offer. Continue and Retry are listed
# up front so the card does not jump around; the component disables them while
# ``cleanup`` is not ``confirmed_stopped``.
_PLANNED_ACTIONS: dict[str, list[dict[str, str]]] = {
    "context_limit": [
        {"id": "fresh_session", "label": "Continue in a fresh session"},
        {"id": "retry", "label": "Retry with a shorter prompt"},
    ],
    "authentication": [
        {"id": "choose_model", "label": "Choose another model"},
        {"id": "open_settings", "label": "Open settings"},
    ],
    "model_unavailable": [
        {"id": "choose_model", "label": "Choose another model"},
        {"id": "open_settings", "label": "Open settings"},
    ],
    "quota_exhausted": [
        {"id": "check_availability", "label": "Check availability"},
        {"id": "choose_model", "label": "Choose another model"},
    ],
    "rate_limited": [
        {"id": "check_availability", "label": "Check availability"},
        {"id": "retry", "label": "Try again"},
    ],
}
_DEFAULT_ACTIONS = [
    {"id": "check_status", "label": "Refresh status"},
    {"id": "continue", "label": "Continue from here"},
    {"id": "retry", "label": "Retry"},
]
# Actions that begin work, so the host must re-validate the turn first.
STARTERS = frozenset({"continue", "retry", "fresh_session"})


def planned_actions(category: str) -> list[dict[str, str]]:
    """The full action set for a failure category, safe to render greyed out."""
    planned = _PLANNED_ACTIONS.get(str(category or "unknown"))
    if planned:
        return [dict(action) for action in planned]
    return [dict(action) for action in _DEFAULT_ACTIONS]


def after_status(recovery: Mapping[str, Any], *, stopped: bool,
                 active: bool = False) -> dict[str, Any]:
    """Return ``recovery`` carrying the actions a status check just allowed.

    ``active`` (the turn still runs) and ``stopped`` false (the check could not
    show the previous work finished) both fall back to the status button alone.
    This only decides what the card renders; the host still validates before it
    starts any turn.
    """
    out: dict[str, Any] = dict(recovery or {})
    category = str(out.get("category") or "unknown")
    details = dict(out.get("details") or {})
    if active:
        out["cleanup"] = "pending"
        out["actions"] = [{"id": "check_status", "label": "Refresh status"}]
        details["Previous work"] = "Still running"
    elif not stopped:
        out["cleanup"] = "unknown"
        out["actions"] = [{"id": "check_status", "label": "Refresh status"}]
        details["Previous work"] = "Not confirmed stopped"
    else:
        out["cleanup"] = "confirmed_stopped"
        out["actions"] = planned_actions(category)
        details["Previous work"] = "Stopped"
    out["details"] = details
    return out
