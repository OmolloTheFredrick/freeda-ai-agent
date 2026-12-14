"""The Outlook account behind the ``email`` tool (Microsoft 365 via office-connect).

Reads (search / read / labels / profile) go straight through. **Writes** — send,
draft, reply, bulk send and apply — are each confirmed on an approval card first,
exactly as the Gmail path does, so nothing here changes the mailbox unasked. Every
call goes through the one MCP session in :mod:`m365_session`.

Message ids are Graph ids (``email_id``). office-connect exposes no conversation
listing, so ``thread`` is not supported: read the message by id (or search the
subject) instead. A threaded *reply draft* is likewise not available; Outlook
replies can be sent (Graph keeps the quoted original and the thread).
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, List

from pyclaw.agents.types import ToolResult

import approvals
import email_recipients
import email_signature
import m365_session

#: Supported without a card.
READONLY = ("search", "read", "labels", "profile")
#: Supported behind an approval card.
WRITES = ("send", "draft", "reply", "send_bulk", "apply")
_APPLY_OPS = ("archive", "read", "unread", "trash", "label")
#: Cap on one bulk send, mirroring ``email_tool._MAX_BULK``.
_MAX_BULK = 25


class OutlookMail:
    """The Outlook mailbox behind the ``email`` tool."""

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        if action == "thread":
            return ToolResult.text(
                "Outlook has no conversation listing; read the message by id "
                "(search the subject) instead.", is_error=True)
        error = self._gate() or self._unsupported(action)
        if error:
            return ToolResult.text(error, is_error=True)
        try:
            if action == "send":
                return await self._send(args)
            if action == "send_bulk":
                return await self._send_bulk(args)
            if action == "draft":
                return await self._draft(args)
            if action == "reply":
                return await self._reply(args)
            if action == "apply":
                return await self._apply(args)
            text = await asyncio.to_thread(self._read, action, args)
        except Exception as exc:  # noqa: BLE001 - never break the turn
            return ToolResult.text(
                f"Outlook {action} failed: {type(exc).__name__}: {exc}", is_error=True)
        return ToolResult.text(text)

    # -- gating ------------------------------------------------------------
    @staticmethod
    def _gate() -> str:
        return m365_session.gate()

    @staticmethod
    def _unsupported(action: str) -> str:
        if action in READONLY or action in WRITES:
            return ""
        return (f"Outlook does not support {action or '(no action)'}; "
                "available: search, read, labels, profile, send, draft, reply, apply.")

    # -- reads -------------------------------------------------------------
    def _read(self, action: str, args: dict) -> str:
        if action == "search":
            return self._search(args)
        if action == "read":
            return self._read_one(args)
        if action == "labels":
            return m365_session.call_text("o365_get_mail_categories", {})
        if action == "profile":
            # office-connect's o365_get_profile is broken; check_connection
            # returns the same email/display_name and works.
            return m365_session.call_text("o365_check_connection", {})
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
        if len(out) == 1 and "limit" in out:
            return m365_session.call_text("o365_list_mail", {"limit": out["limit"]})
        return m365_session.call_text("o365_search_mail", out)

    @staticmethod
    def _read_one(args: dict) -> str:
        mid = str(args.get("message_id") or args.get("email_id") or "").strip()
        if not mid:
            return "Outlook read needs a message_id."
        return m365_session.call_text(
            "o365_get_mail", {"email_id": mid, "body_format": "text"})

    # -- writes (each confirmed on a card) ---------------------------------
    async def _send(self, args: dict) -> ToolResult:
        draft_id = str(args.get("draft_id") or "").strip()
        if draft_id:
            return await self._card(
                title="Freeda wants to send an Outlook draft",
                summary=f"Send the Outlook draft {draft_id}",
                code=f"Draft id: {draft_id}",
                meta=[{"label": "Account", "value": "Outlook", "icon": "mail"}],
                question="Send this draft as it stands?",
                approve="Send draft", kind="office_send",
                run=lambda: m365_session.call_text(
                    "o365_send_mail_draft", {"email_id": draft_id}),
                done=f"Draft sent via Outlook ({draft_id}).",
            )
        to = self._recipients(args.get("to") or args.get("to_email") or args.get("email"))
        if not to:
            return ToolResult.text("Error: 'to' is required for action=send.", is_error=True)
        body = str(args.get("body") or "")
        if not body:
            return ToolResult.text("Error: 'body' is required for action=send.", is_error=True)
        subject = str(args.get("subject") or "(no subject)")
        who = email_signature.style_from(args) or email_signature.FREDA
        signed = email_signature.text_body(body, self._register(to[0]), who)
        payload: dict[str, Any] = {"to": to, "subject": subject, "body": signed}
        if args.get("cc"):
            payload["cc"] = self._recipients(args.get("cc"))
        if args.get("bcc"):
            payload["bcc"] = self._recipients(args.get("bcc"))
        preview = (f"To: {', '.join(to)}\nSubject: {subject}\n\n{signed}\n\n"
                   f"[{email_signature.card_note(who)}]")
        return await self._card(
            title="Freeda wants to send an Outlook email",
            summary=f"Send to {', '.join(to)} — subject '{subject}'",
            code=preview,
            meta=[{"label": "Account", "value": "Outlook", "icon": "mail"},
                  {"label": "To", "value": ", ".join(to)[:80], "icon": "user"}],
            question="Send this?", approve="Send", kind="office_send",
            run=lambda: m365_session.call_text("o365_send_mail", payload),
        )

    async def _draft(self, args: dict) -> ToolResult:
        # A draft is not a send, so it is created immediately (like Gmail's).
        to = self._recipients(args.get("to") or args.get("to_email") or args.get("email"))
        body = str(args.get("body") or "")
        if not to or not body:
            return ToolResult.text("Error: 'to' and 'body' are required for action=draft.",
                                   is_error=True)
        who = email_signature.style_from(args) or email_signature.FREDA
        signed = email_signature.text_body(body, self._register(to[0]), who)
        payload: dict[str, Any] = {
            "to": to, "subject": str(args.get("subject") or "(no subject)"), "body": signed}
        if args.get("cc"):
            payload["cc"] = self._recipients(args.get("cc"))
        if args.get("bcc"):
            payload["bcc"] = self._recipients(args.get("bcc"))
        text = await asyncio.to_thread(m365_session.call_text, "o365_create_mail_draft", payload)
        return ToolResult.text(f"Outlook draft created to {', '.join(to)}. {text}")

    async def _reply(self, args: dict) -> ToolResult:
        mid = str(args.get("message_id") or args.get("email_id") or "").strip()
        body = str(args.get("body") or "")
        if not mid or not body:
            return ToolResult.text(
                "Error: 'message_id' and 'body' are required for action=reply.", is_error=True)
        who = email_signature.style_from(args) or email_signature.FREDA
        signed = email_signature.text_body(body, self._register(str(args.get("to") or "")), who)
        payload: dict[str, Any] = {"email_id": mid, "body": signed}
        if args.get("reply_all"):
            payload["reply_all"] = True
        return await self._card(
            title="Freeda wants to reply via Outlook",
            summary=f"Reply to Outlook message {mid}",
            code=f"{signed}\n\n[{email_signature.card_note(who)}]",
            meta=[{"label": "Account", "value": "Outlook", "icon": "mail"},
                  {"label": "Message", "value": mid[:24], "icon": "mail-open"}],
            question="Send this reply?", approve="Send reply", kind="office_send",
            run=lambda: m365_session.call_text("o365_reply_to_mail", payload),
        )

    async def _send_bulk(self, args: dict) -> ToolResult:
        """Send several independent Outlook messages under one approval card."""
        items = [m for m in (args.get("messages") or []) if isinstance(m, dict)]
        if not items:
            return ToolResult.text(
                "Error: give 'messages' (a list of to/subject/body) for action=send_bulk.",
                is_error=True)
        if len(items) > _MAX_BULK:
            return ToolResult.text(
                f"Error: {len(items)} messages is more than the {_MAX_BULK} I will send "
                "under one approval; split the batch.", is_error=True)
        payloads: List[dict] = []
        preview: List[str] = []
        for i, item in enumerate(items, 1):
            to = self._recipients(item.get("to") or item.get("to_email") or item.get("email"))
            body = str(item.get("body") or "")
            if not to or not body:
                return ToolResult.text(
                    f"Error: message {i} needs both 'to' and 'body'.", is_error=True)
            subject = str(item.get("subject") or "(no subject)")
            who = email_signature.style_from(item) or email_signature.FREDA
            signed = email_signature.text_body(body, self._register(to[0]), who)
            payloads.append({"to": to, "subject": subject, "body": signed})
            preview.append(f"--- {i}. Outlook \u2192 {', '.join(to)} \u00b7 '{subject}' "
                           f"[{email_signature.card_note(who)}] ---\n{signed}")
        return await self._card(
            title="Freeda wants to send Outlook emails",
            summary=f"Send {len(payloads)} Outlook message(s)",
            code="\n\n".join(preview),
            meta=[{"label": "Account", "value": "Outlook", "icon": "mail"},
                  {"label": "Count", "value": str(len(payloads)), "icon": "mail"}],
            question=f"Send these {len(payloads)} emails?", approve="Send all",
            kind="office_send", run=lambda: self._run_bulk(payloads))

    @staticmethod
    def _run_bulk(payloads: List[dict]) -> str:
        lines = []
        for payload in payloads:
            try:
                lines.append(m365_session.call_text("o365_send_mail", payload))
            except Exception as exc:  # noqa: BLE001 - report per message, never abort
                lines.append(f"failed {', '.join(payload.get('to') or [])}: "
                             f"{type(exc).__name__}: {exc}")
        return f"Sent {len(payloads)} Outlook message(s):\n" + "\n".join(lines)

    async def _apply(self, args: dict) -> ToolResult:
        ids = [str(x).strip() for x in (args.get("message_ids") or []) if str(x).strip()]
        op = str(args.get("op") or "").strip().lower()
        if not ids:
            return ToolResult.text("Error: message_ids is required for action=apply.",
                                   is_error=True)
        if op not in _APPLY_OPS:
            return ToolResult.text(
                f"Outlook apply supports {', '.join(_APPLY_OPS)} (not {op!r}).",
                is_error=True)
        calls = [self._apply_call(op, mid, args) for mid in ids]
        code = "\n".join(f"- {mid}" for mid in ids)
        return await self._card(
            title="Freeda wants to change your Outlook mailbox",
            summary=f"{op.capitalize()} {len(ids)} Outlook message(s)",
            code=code,
            meta=[{"label": "Account", "value": "Outlook", "icon": "mail"},
                  {"label": "Action", "value": op, "icon": "mail-open"}],
            question="Should I go ahead?", approve="Do it", kind="office_apply",
            run=lambda: self._run_apply(calls, op, len(ids)),
        )

    @staticmethod
    def _apply_call(op: str, mid: str, args: dict) -> tuple[str, dict[str, Any]]:
        if op in ("read", "unread"):
            return ("o365_flag_mail_read", {"email_id": mid, "is_read": op == "read"})
        if op == "trash":
            return ("o365_delete_mail", {"email_id": mid})
        if op == "archive":
            return ("o365_move_mail", {"email_id": mid, "destination": "archive"})
        categories = [str(c).strip() for c in (args.get("labels") or []) if str(c).strip()]
        return ("o365_set_mail_categories", {"email_id": mid, "categories": categories})

    @staticmethod
    def _run_apply(calls: List[tuple[str, dict]], op: str, count: int) -> str:
        lines = []
        for tool, payload in calls:
            try:
                lines.append(m365_session.call_text(tool, payload))
            except Exception as exc:  # noqa: BLE001 - report per message
                lines.append(f"failed {payload.get('email_id', '?')}: "
                             f"{type(exc).__name__}: {exc}")
        return f"{op.capitalize()} {count} Outlook message(s):\n" + "\n".join(lines)

    # -- the card ----------------------------------------------------------
    async def _card(self, *, title: str, summary: str, code: str, meta: list,
                    question: str, approve: str, kind: str,
                    run: Callable[[], str], done: str = "") -> ToolResult:
        decision = await asyncio.to_thread(
            approvals.request_approval,
            title=title, message=summary, code=code, meta=meta,
            question=question, approve_label=approve, deny_label="Cancel", kind=kind,
        )
        if not decision.approved:
            return ToolResult.text(f"Not sent: {decision.reason}.")
        text = await asyncio.to_thread(run)
        return ToolResult.text(done or text)

    # -- small helpers -----------------------------------------------------
    @staticmethod
    def _recipients(value: Any) -> List[str]:
        items = value if isinstance(value, (list, tuple)) else \
            str(value or "").replace(";", ",").split(",")
        return [str(x).strip() for x in items if str(x).strip()]

    @staticmethod
    def _register(address: str) -> str:
        try:
            return str((email_recipients.resolve(address) or {}).get("register") or "")
        except Exception:  # noqa: BLE001 - a lookup must never block a send
            return ""
