"""Conservative, sanitized recovery guidance for terminal turn failures.

This rollout is display-only. It deliberately never offers a retry or
continuation: a local request-handler acknowledgement does not prove that every
backend's work tree or remote request has stopped. Enable the shared desktop and
mobile presentation with
``FREEDA_TURN_RECOVERY_UI=1`` after reviewing the safe-status flow.
"""
from __future__ import annotations

import os
from typing import Any


def enabled() -> bool:
    """Whether the optional desktop/mobile recovery block is enabled (default off)."""
    return os.environ.get("FREEDA_TURN_RECOVERY_UI", "0").strip() == "1"


def classify_failure(error: Any, mode: str = "chat") -> dict[str, Any]:
    """Return a user-safe category and status-only action for a terminal error.

    The original exception remains in the existing error field for support and
    compatibility. This structured object contains only a stable category and
    plain-language guidance; raw provider text is never copied into it.
    """
    text = str(error or "").lower()
    if any(term in text for term in ("timeout", "timed out", "deadline exceeded")):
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

    # `mode` is included only as a safe category hint; action eligibility does
    # not depend on it until cleanup acknowledgement exists across all drivers.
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
