"""The Outlook account behind the ``email`` tool (Microsoft 365 via office-connect).

Slices 1-2: **reads only** — search, read, categories and profile — through the
one MCP session in :mod:`m365_session`. Writes (reply, draft, send, apply) are
deliberately absent; they arrive later behind the approval card, exactly as the
Gmail path does, so nothing here can change the mailbox.

Message ids are Graph ids (``email_id``), and search takes Graph's structured
filters / KQL, not Gmail's ``is:unread`` syntax.
"""
from __future__ import annotations

import asyncio
from typing import Any

from pyclaw.agents.types import ToolResult

import m365_session

#: What this slice supports. Everything else in the email tool's action set is
#: a write (reply/draft/send/apply) or a thread lookup, and is not built yet.
READONLY = ("search", "read", "labels", "profile")


def owner_only_error() -> str:
    """An error string when the caller is not the owner, else ''."""
    try:
        from freeda_core import access

        principal = access.effective()
    except Exception:  # noqa: BLE001 - an unset principal is the local owner
        return ""
    if str(getattr(principal, "role", "") or "") != "owner":
        return "Microsoft 365 is owner-only."
    return ""


class OutlookMail:
    """The Outlook mailbox behind the ``email`` tool (read-only for now)."""

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        error = self._gate() or self._unsupported(action)
        if error:
            return ToolResult.text(error, is_error=True)
        try:
            text = await asyncio.to_thread(self._run, action, args)
        except Exception as exc:  # noqa: BLE001 - never break the turn
            return ToolResult.text(
                f"Outlook {action} failed: {type(exc).__name__}: {exc}", is_error=True)
        return ToolResult.text(text)

    # -- gating ------------------------------------------------------------
    @staticmethod
    def _gate() -> str:
        if not m365_session.enabled():
            return "The Outlook account is off (set FREEDA_OFFICE_365=1)."
        if not m365_session.available():
            return m365_session.setup_hint() or "office-connect is not ready."
        return owner_only_error()

    @staticmethod
    def _unsupported(action: str) -> str:
        if action in READONLY:
            return ""
        return (f"Outlook does not support {action or '(no action)'} yet; "
                "only search, read, labels and profile are available "
                "(sending and drafts come later, behind the approval card).")

    # -- the calls (sync; run on a worker thread) --------------------------
    def _run(self, action: str, args: dict) -> str:
        if action == "search":
            return self._search(args)
        if action == "read":
            return self._read(args)
        if action == "labels":
            return m365_session.call_text("o365_get_mail_categories", {})
        if action == "profile":
            return m365_session.call_text("o365_get_profile", {})
        return f"Unknown Outlook action {action!r}."

    @staticmethod
    def _search(args: dict) -> str:
        out: dict[str, Any] = {}
        query = str(args.get("query") or "").strip()
        if query:
            out["query"] = query
        for key in ("from", "to", "subject"):
            value = str(args.get(key) or "").strip()
            if value:
                out[key] = value
        try:
            out["limit"] = max(1, min(int(args.get("max_results") or 10), 50))
        except (TypeError, ValueError):
            out["limit"] = 10
        # No filters at all: list the inbox rather than run an empty search.
        if len(out) == 1 and "limit" in out:
            return m365_session.call_text("o365_list_mail", {"limit": out["limit"]})
        return m365_session.call_text("o365_search_mail", out)

    @staticmethod
    def _read(args: dict) -> str:
        mid = str(args.get("message_id") or args.get("email_id") or "").strip()
        if not mid:
            return "Outlook read needs a message_id."
        return m365_session.call_text(
            "o365_get_mail", {"email_id": mid, "body_format": "text"})
