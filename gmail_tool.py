"""Freeda tool for the user's Gmail inbox: search, read, draft, reply, and send.

Read and draft are immediate. Anything that *leaves the mailbox* (``send``, and
``reply`` with ``mode="send"``) is shown to the user on the approval card first;
if no UI is attached the request is denied rather than sent silently. See
``gmail_client.py`` for the one-time OAuth setup.
"""
from __future__ import annotations

import asyncio
import base64
import re
from email.message import EmailMessage
from email.utils import parseaddr
from html import unescape
from typing import Any, Dict, Optional

import approvals
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import email_signature
import gmail_client

# Metadata headers we surface in list/search results.
_LIST_HEADERS = ["From", "To", "Cc", "Subject", "Date"]

# Keep responses small enough to read in a chat turn.
_MAX_RESULTS_CAP = 25


def _header(payload: dict, name: str) -> str:
    for row in payload.get("headers", []) or []:
        if str(row.get("name", "")).lower() == name.lower():
            return str(row.get("value", ""))
    return ""


def _decode(data: str) -> str:
    if not data:
        return ""
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (ValueError, base64.binascii.Error):
        return ""
    return raw.decode("utf-8", errors="replace")


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    text = re.sub(r"(?s)<br\s*/?>", "\n", text)
    text = re.sub(r"(?s)</p>", "\n\n", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _extract_body(payload: dict, prefer: str = "text/plain") -> str:
    """Best-effort plain text for a message payload.

    ``prefer`` picks which part wins when both are present; callers asking for
    HTML still fall back to plain text so nothing comes back empty.
    """
    plain, html = "", ""

    def walk(part: dict) -> None:
        nonlocal plain, html
        mime = str(part.get("mimeType", ""))
        data = (part.get("body") or {}).get("data")
        if mime == "text/plain" and data and not plain:
            plain = _decode(data)
        elif mime == "text/html" and data and not html:
            html = _strip_html(_decode(data))
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    if prefer == "text/html" and html:
        return html
    return plain or html


def _brief(message: dict, index: Optional[int] = None) -> str:
    payload = message.get("payload") or {}
    sender = _header(payload, "From") or "(unknown sender)"
    subject = _header(payload, "Subject") or "(no subject)"
    date = _header(payload, "Date")
    prefix = f"{index}. " if index is not None else ""
    line = f"{prefix}[{message.get('id', '?')}] {sender} — {subject}"
    if date:
        line += f" ({date})"
    snippet = message.get("snippet")
    if snippet:
        line += f"\n     {snippet[:160]}"
    return line


class GmailTool(BaseTool):
    name = "gmail"
    description = (
        "Read and act on the user's Gmail inbox. "
        "action=search finds messages (query uses Gmail search syntax, e.g. "
        "'is:unread', 'from:alice', 'subject:invoice', 'newer_than:7d'); "
        "action=read opens one message by id; action=thread opens a whole "
        "conversation; action=reply answers a message in its thread (mode='draft' "
        "or 'send'); action=draft creates a new draft; action=send sends a new "
        "message; action=labels lists mailbox labels; action=profile shows the "
        "signed-in address. Freeda's own signature is appended to every message "
        "automatically; do not add one yourself. Sending is always confirmed by "
        "the user first."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "search", "read", "thread", "reply",
                    "draft", "send", "labels", "profile",
                ],
                "description": "What to do.",
            },
            "query": {
                "type": "string",
                "description": "Gmail search query (action=search). Defaults to 'in:inbox'.",
            },
            "message_id": {
                "type": "string",
                "description": "Message id (action=read, or the message to answer for action=reply).",
            },
            "thread_id": {
                "type": "string",
                "description": "Thread id (action=thread, or to force a thread on draft/send).",
            },
            "to": {"type": "string", "description": "Recipient(s), comma-separated (draft/send)."},
            "cc": {"type": "string", "description": "Cc recipient(s), comma-separated."},
            "bcc": {"type": "string", "description": "Bcc recipient(s), comma-separated."},
            "subject": {"type": "string", "description": "Subject line (draft/send)."},
            "body": {"type": "string", "description": "Message body, plain text."},
            "mode": {
                "type": "string",
                "enum": ["draft", "send"],
                "description": "For action=reply: prepare a draft or send it. Defaults to 'draft'.",
            },
            "max_results": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_RESULTS_CAP,
                "description": "How many results action=search returns (default 10).",
            },
        },
        "required": ["action"],
    }

    def __init__(self):
        super().__init__()
        self._ready = gmail_client.is_configured()
        self._hint = "" if self._ready else gmail_client.setup_hint()

    # -- helpers ----------------------------------------------------------
    def _service(self):
        try:
            return gmail_client.build_service()
        except Exception as exc:
            raise RuntimeError(gmail_client.setup_hint() or str(exc)) from exc

    @staticmethod
    def _signed(body: str) -> str:
        """Freeda signs everything she sends, so recipients know it is her."""
        return email_signature.text_body(body)

    def _get_message(self, message_id: str, fmt: str = "full") -> dict:
        return (
            self._service()
            .users()
            .messages()
            .get(userId="me", id=message_id, format=fmt)
            .execute()
        )

    def _send_or_draft(self, message: EmailMessage, thread_id: Optional[str], send: bool) -> dict:
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        body: Dict[str, Any] = {"raw": raw}
        if thread_id:
            body["threadId"] = thread_id
        svc = self._service().users()
        if send:
            return svc.messages().send(userId="me", body=body).execute()
        return svc.drafts().create(userId="me", body={"message": body}).execute()

    # -- actions ----------------------------------------------------------
    def _act_search(self, args: dict) -> str:
        query = str(args.get("query") or "in:inbox")
        limit = max(1, min(int(args.get("max_results") or 10), _MAX_RESULTS_CAP))
        svc = self._service().users()
        listing = svc.messages().list(userId="me", q=query, maxResults=limit).execute()
        ids = [m["id"] for m in listing.get("messages", []) or []]
        if not ids:
            return f"No messages matched '{query}'."
        lines = [f"Gmail search '{query}' — {len(ids)} shown:"]
        for i, mid in enumerate(ids, 1):
            msg = self._get_message(mid, fmt="metadata")
            lines.append(_brief(msg, index=i))
        if listing.get("nextPageToken"):
            lines.append("(more results available; narrow the query to see them)")
        return "\n".join(lines)

    def _act_read(self, args: dict) -> str:
        mid = str(args.get("message_id") or "").strip()
        if not mid:
            return "Error: message_id is required for action=read."
        msg = self._get_message(mid, fmt="full")
        payload = msg.get("payload") or {}
        body = _extract_body(payload)
        parts = [
            f"From: {_header(payload, 'From')}",
            f"To: {_header(payload, 'To')}",
        ]
        if _header(payload, "Cc"):
            parts.append(f"Cc: {_header(payload, 'Cc')}")
        parts.append(f"Subject: {_header(payload, 'Subject')}")
        parts.append(f"Date: {_header(payload, 'Date')}")
        parts.append(f"Message-ID: {_header(payload, 'Message-ID')}")
        label_ids = ", ".join(msg.get("labelIds", []) or [])
        if label_ids:
            parts.append(f"Labels: {label_ids}")
        parts.append("")
        parts.append(body or "(no readable text body; it may be an attachment-only message)")
        return "\n".join(parts)

    def _act_thread(self, args: dict) -> str:
        tid = str(args.get("thread_id") or "").strip()
        if not tid:
            return "Error: thread_id is required for action=thread."
        thread = (
            self._service().users().threads().get(userId="me", id=tid, format="full").execute()
        )
        messages = thread.get("messages", []) or []
        lines = [f"Thread {tid} — {len(messages)} message(s):"]
        for i, msg in enumerate(messages, 1):
            payload = msg.get("payload") or {}
            lines.append("")
            lines.append(
                f"--- {i}. {_header(payload, 'From')} · {_header(payload, 'Date')} "
                f"· id {msg.get('id', '?')} ---"
            )
            lines.append(f"Subject: {_header(payload, 'Subject')}")
            lines.append(_extract_body(payload))
        return "\n".join(lines)

    def _act_reply(self, args: dict) -> tuple[str, Optional[dict]]:
        """Returns (text, approval_payload) where payload is set only for sends."""
        mid = str(args.get("message_id") or "").strip()
        if not mid:
            return "Error: message_id is required for action=reply.", None
        raw_body = str(args.get("body") or "")
        if not raw_body:
            return "Error: body is required for action=reply.", None
        body = self._signed(raw_body)
        mode = str(args.get("mode") or "draft")
        original = self._get_message(mid, fmt="metadata")
        payload = original.get("payload") or {}
        orig_from = _header(payload, "From")
        _, orig_addr = parseaddr(orig_from)
        msg_id = _header(payload, "Message-ID")
        subject = _header(payload, "Subject")
        if subject and not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        references = " ".join(x for x in [_header(payload, "References"), msg_id] if x)

        message = EmailMessage()
        message["To"] = str(args.get("to") or orig_addr or orig_from)
        if args.get("cc"):
            message["Cc"] = str(args["cc"])
        if args.get("bcc"):
            message["Bcc"] = str(args["bcc"])
        message["Subject"] = subject or "Re:"
        if msg_id:
            message["In-Reply-To"] = msg_id
            message["References"] = references
        message.set_content(body)

        thread_id = str(args.get("thread_id") or original.get("threadId") or "") or None
        if mode == "send":
            summary = (
                f"Reply to {orig_from} — subject '{message['Subject']}' "
                f"in thread {thread_id or '(new)'}"
            )
            return "", {
                "preview": f"To: {message['To']}\nSubject: {message['Subject']}\n\n{body}",
                "summary": summary,
                "message": message,
                "thread_id": thread_id,
            }
        sent = self._send_or_draft(message, thread_id, send=False)
        draft_id = (sent.get("draft") or {}).get("id") or sent.get("id")
        return (
            f"Draft reply created to {message['To']} "
            f"(subject '{message['Subject']}', draft id {draft_id}).",
            None,
        )

    def _act_draft(self, args: dict) -> str:
        to = str(args.get("to") or "").strip()
        raw_body = str(args.get("body") or "")
        if not to or not raw_body:
            return "Error: 'to' and 'body' are required for action=draft."
        body = self._signed(raw_body)
        message = EmailMessage()
        message["To"] = to
        if args.get("cc"):
            message["Cc"] = str(args["cc"])
        if args.get("bcc"):
            message["Bcc"] = str(args["bcc"])
        message["Subject"] = str(args.get("subject") or "(no subject)")
        message.set_content(body)
        thread_id = str(args.get("thread_id") or "") or None
        created = self._send_or_draft(message, thread_id, send=False)
        draft_id = (created.get("draft") or {}).get("id") or created.get("id")
        return f"Draft created to {to} (subject '{message['Subject']}', draft id {draft_id})."

    def _compose(self, args: dict) -> tuple[str, Optional[dict]]:
        to = str(args.get("to") or "").strip()
        raw_body = str(args.get("body") or "")
        if not to or not raw_body:
            return "Error: 'to' and 'body' are required for action=send.", None
        body = self._signed(raw_body)
        subject = str(args.get("subject") or "(no subject)")
        message = EmailMessage()
        message["To"] = to
        if args.get("cc"):
            message["Cc"] = str(args["cc"])
        if args.get("bcc"):
            message["Bcc"] = str(args["bcc"])
        message["Subject"] = subject
        message.set_content(body)
        thread_id = str(args.get("thread_id") or "") or None
        return "", {
            "preview": f"To: {to}\nSubject: {subject}\n\n{body}",
            "summary": f"Send a new email to {to} — subject '{subject}'",
            "message": message,
            "thread_id": thread_id,
        }

    def _act_labels(self) -> str:
        labels = self._service().users().labels().list(userId="me").execute().get("labels", []) or []
        names = sorted(str(lbl.get("name", "")) for lbl in labels)
        return "Gmail labels: " + ", ".join(n for n in names if n)

    def _act_profile(self) -> str:
        who = gmail_client.profile().get("emailAddress", "(unknown)")
        return f"Signed in to Gmail as {who}."

    # -- entry point ------------------------------------------------------
    async def execute(self, call_id: str, args: dict) -> ToolResult:
        if not self._ready:
            return ToolResult.text(self._hint, is_error=True)

        action = str(args.get("action") or "").strip().lower()
        if not action:
            return ToolResult.text("Error: 'action' is required.", is_error=True)

        try:
            if action == "search":
                return ToolResult.text(await asyncio.to_thread(self._act_search, args))
            if action == "read":
                return ToolResult.text(await asyncio.to_thread(self._act_read, args))
            if action == "thread":
                return ToolResult.text(await asyncio.to_thread(self._act_thread, args))
            if action == "labels":
                return ToolResult.text(await asyncio.to_thread(self._act_labels))
            if action == "profile":
                return ToolResult.text(await asyncio.to_thread(self._act_profile))

            if action == "draft":
                return ToolResult.text(await asyncio.to_thread(self._act_draft, args))

            if action in ("reply", "send"):
                builder = self._act_reply if action == "reply" else self._compose
                error, pending = await asyncio.to_thread(builder, args)
                if pending is None:
                    return ToolResult.text(error, is_error=error.startswith("Error"))
                decision = await asyncio.to_thread(
                    approvals.request_approval,
                    title="Freeda wants to send an email",
                    message=pending["summary"],
                    code=pending["preview"],
                    meta=[{"label": "Account", "value": "Gmail", "icon": "mail"}],
                    question="Do you want me to send this email?",
                    approve_label="Send",
                    deny_label="Cancel",
                    kind="gmail_send",
                )
                if not decision.approved:
                    return ToolResult.text(f"Not sent: {decision.reason}.")
                result = await asyncio.to_thread(
                    self._send_or_draft,
                    pending["message"],
                    pending["thread_id"],
                    True,
                )
                return ToolResult.text(f"Email sent (id {result.get('id', '?')}).")

            return ToolResult.text(f"Unknown action '{action}'.", is_error=True)
        except Exception as exc:
            return ToolResult.text(
                f"Gmail {action} failed: {type(exc).__name__}: {exc}", is_error=True
            )


if __name__ == "__main__":  # smoke check: python gmail_tool.py
    tool = GmailTool()
    print("ready" if tool._ready else f"not ready — {tool._hint}")
