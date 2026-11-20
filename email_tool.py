"""The email tool: one surface, two providers.

This is the single email entry point Freeda sees. It fronts both transports so
the model never has to guess which one exists:

  * **Gmail** (``gmail_tool``) is the *interactive* provider — search, read,
    threads, recipients, labels, drafts, replies, archiving, and sending inside
    a conversation. Messages keep their thread and Sent copy, so replies stay
    together.
  * **Brevo** (``brevo_client``) is the *one-off* provider — fire-and-forget
    sends for notifications, receipts, and machine recipients, where continuity
    does not matter.

Routing lives in ``email_providers``. A reply or a draft is always Gmail. A new
send defaults to Gmail, but goes to Brevo when the recipient is automated or
``one_off=true``; ``provider`` overrides the choice, and if the chosen provider
is not configured the other one is used and the substitution is reported.

Everything that changes state — every send, and every mailbox ``apply`` — is
shown on an approval card first. Reading and the recipient lookup are immediate.
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

import approvals
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import brevo_client
import email_providers
import email_recipients
import email_signature
from gmail_tool import GmailTool

# Actions that are pure Gmail (a conversation and its metadata live there).
_INTERACTIVE_ACTIONS = (
    "search", "read", "thread", "recipient", "labels", "profile",
    "reply", "draft", "apply",
)


class EmailTool(BaseTool):
    name = "email"
    description = (
        "Read and send email. One tool, two providers, chosen automatically. "
        "action=search finds Gmail messages (Gmail search syntax, e.g. "
        "'is:unread', 'from:alice', 'newer_than:7d'); action=read opens one "
        "message; action=thread opens a conversation; action=recipient reports "
        "someone's relationship and the right register before you write (a note "
        "to a girlfriend should not read like one to a recruiter or a delivery "
        "service); action=labels lists labels; action=profile shows the signed-in "
        "address; action=providers shows which transports are configured and how "
        "a message would be routed. "
        "action=reply answers a message in its thread (mode='draft' or 'send'); "
        "action=draft creates a Gmail draft; action=send sends a new message; "
        "action=apply archives, marks read/unread, stars, labels or trashes known "
        "message ids (op=archive|read|unread|star|unstar|trash|label). "
        "Sending to a conversation goes out through Gmail so the thread and Sent "
        "copy are kept; one-off, no-reply sends (notifications, receipts, "
        "no-reply@ recipients) go out through Brevo and are not threaded. Set "
        "one_off=true to force the Brevo path, or provider='gmail'/'brevo' to "
        "force a transport. Freeda's signature is added automatically and the "
        "send card asks whether to include it; do not write one yourself. Every "
        "send and every apply is confirmed by the user first."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "search", "read", "thread", "recipient", "labels", "profile",
                    "providers", "reply", "draft", "send", "apply",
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
            "name": {"type": "string", "description": "Person's name (action=recipient)."},
            "email": {"type": "string", "description": "Person's email address (action=recipient), or the recipient for draft/send."},
            "to": {"type": "string", "description": "Recipient(s), comma-separated (send/draft)."},
            "to_email": {"type": "string", "description": "Alias for 'to' (send)."},
            "to_name": {"type": "string", "description": "Recipient display name (send)."},
            "cc": {"type": "string", "description": "Cc recipient(s), comma-separated."},
            "bcc": {"type": "string", "description": "Bcc recipient(s), comma-separated."},
            "subject": {"type": "string", "description": "Subject line (send/draft)."},
            "body": {"type": "string", "description": "Message body, plain text."},
            "mode": {
                "type": "string",
                "enum": ["draft", "send"],
                "description": "For action=reply: prepare a draft or send it. Defaults to 'draft'.",
            },
            "provider": {
                "type": "string",
                "enum": ["gmail", "brevo"],
                "description": (
                    "Force a transport for action=send. Gmail keeps the thread; "
                    "Brevo sends once with no thread. Leave unset to route "
                    "automatically."
                ),
            },
            "one_off": {
                "type": "boolean",
                "description": (
                    "Send once with no reply expected (Brevo) rather than into a "
                    "Gmail conversation. Usually inferred from the recipient."
                ),
            },
            "signature": {
                "type": "boolean",
                "description": (
                    "Whether to include Freeda's signature. Leave unset to let the "
                    "user choose on the send card."
                ),
            },
            "message_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Message ids to act on (action=apply).",
            },
            "op": {
                "type": "string",
                "enum": ["archive", "read", "unread", "star", "unstar", "trash", "label"],
                "description": "What to do to message_ids (action=apply).",
            },
            "labels": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Label names to add (action=apply, op=label).",
            },
            "remove_labels": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Label names to remove (action=apply, op=label).",
            },
            "max_results": {
                "type": "integer",
                "minimum": 1,
                "maximum": 25,
                "description": "How many results action=search returns (default 10).",
            },
        },
        "required": ["action"],
    }

    def __init__(self):
        super().__init__()
        self._gmail = GmailTool()

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _recipient(address: str) -> Optional[Dict[str, Any]]:
        try:
            return email_recipients.resolve(address)
        except Exception:  # a lookup must never block a send
            return None

    @staticmethod
    def _to(args: dict) -> str:
        return str(args.get("to") or args.get("to_email") or args.get("email") or "").strip()

    @staticmethod
    def _body(body: str, include: bool, register: str = "") -> str:
        """Signed or raw body, using the one shared signature module."""
        if not include:
            return (body or "").strip()
        return email_signature.text_body(body, register)

    def _act_providers(self) -> str:
        available = email_providers.availability()
        lines = ["Email providers:"]
        for name, ok in available.items():
            lines.append(f"  {name}: {'ready' if ok else 'not configured'}")
            if not ok:
                hint = (
                    brevo_client.setup_hint() if name == email_providers.BREVO
                    else "run `python gmail_client.py auth` once"
                )
                if hint:
                    lines.append(f"    {hint}")
        gmail_ready = available[email_providers.GMAIL]
        brevo_ready = available[email_providers.BREVO]
        if gmail_ready:
            lines.append("Default: conversations and replies go via Gmail "
                         "(threaded, saved to Sent).")
        if brevo_ready:
            lines.append("One-off, no-reply sends go via Brevo (no thread, no Sent copy).")
        return "\n".join(lines)

    # -- sending -----------------------------------------------------------
    async def _send(self, args: dict) -> ToolResult:
        to = self._to(args)
        if not to:
            return ToolResult.text("Error: 'to' is required for action=send.", is_error=True)
        body = str(args.get("body") or "")
        if not body:
            return ToolResult.text("Error: 'body' is required for action=send.", is_error=True)

        recipient = self._recipient(to)
        kind = email_providers.recommended_kind(
            one_off=bool(args.get("one_off")), recipient=recipient
        )
        try:
            choice = await asyncio.to_thread(
                email_providers.choose, kind, args.get("provider")
            )
        except ValueError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)

        if choice.provider == email_providers.BREVO:
            return await self._send_brevo(args, choice, recipient)
        # Gmail builds its own approval card, including the signature question.
        forwarded = dict(args)
        forwarded["action"] = "send"
        forwarded.setdefault("to", to)
        return await self._gmail.execute("send", forwarded)

    async def _send_brevo(
        self, args: dict, choice: email_providers.Choice,
        recipient: Optional[Dict[str, Any]],
    ) -> ToolResult:
        to = self._to(args)
        subject = str(args.get("subject") or "(no subject)")
        body = str(args.get("body") or "")
        to_name = str(args.get("to_name") or "")
        info = recipient or {}

        explicit = args.get("signature")
        if explicit is None:
            include = bool(info.get("signature_recommended", True))
            if include:
                options = [{"id": "plain", "label": "Send without signature"}]
                approve_label = "Send with signature"
                question = "Send this? Use the second button to leave my signature off."
            else:
                options = [{"id": "signed", "label": "Include my signature"}]
                approve_label = "Send"
                question = (
                    "Send this? This looks like an automated sender, so I left "
                    "my signature off."
                )
        else:
            include = bool(explicit)
            options = []
            approve_label = "Send"
            question = "Send this?"

        meta = [
            {"label": "Provider", "value": "Brevo (one-off)", "icon": "mail"},
            {"label": "From", "value": brevo_client.sender_email(), "icon": "user"},
        ]
        if info:
            meta.append({
                "label": "Recipient",
                "value": email_recipients.describe(info)[:80] or to[:80],
                "icon": "user",
            })
        signature_note = "My signature is included." if include else "No signature."
        signed_body = self._body(body, include, str(info.get("register") or ""))
        preview = (
            f"To: {to}\nSubject: {subject}\n\n{signed_body}\n\n[{signature_note}]"
        )

        decision = await asyncio.to_thread(
            approvals.request_approval,
            title="Freeda wants to send an email",
            message=f"One-off send to {to} via Brevo — subject '{subject}'",
            code=preview,
            meta=meta,
            question=question,
            approve_label=approve_label,
            deny_label="Cancel",
            kind="email_send",
            options=options,
        )
        if not decision.approved:
            return ToolResult.text(f"Not sent: {decision.reason}.")
        if decision.option == "plain":
            include = False
        elif decision.option == "signed":
            include = True

        try:
            result = await asyncio.to_thread(
                brevo_client.send,
                to=to, subject=subject, body=body, to_name=to_name, signed=include,
                register=str(info.get("register") or ""),
            )
        except Exception as exc:
            return ToolResult.text(f"Brevo send failed: {exc}", is_error=True)

        message_id = result.get("messageId") or result.get("messageID") or "?"
        ending = "with my signature" if include else "without a signature"
        note = (
            f" (fell back from {choice.switched_from}, which is not configured)"
            if choice.fell_back else ""
        )
        return ToolResult.text(
            f"Email sent to {to} via Brevo{note} (message id {message_id}, {ending}). "
            "This one-off send is not threaded and is not in Gmail's Sent."
        )

    # -- entry point -------------------------------------------------------
    async def execute(self, call_id: str, args: dict) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        if not action:
            return ToolResult.text("Error: 'action' is required.", is_error=True)

        try:
            if action == "providers":
                return ToolResult.text(await asyncio.to_thread(self._act_providers))
            if action == "send":
                return await self._send(args)

            forced_brevo = str(args.get("provider") or "").strip().lower() == email_providers.BREVO
            if action in ("reply", "draft") and forced_brevo:
                return ToolResult.text(
                    f"Error: a {action} lives in a Gmail conversation, so it cannot "
                    "go via Brevo. Use action=send with one_off=true for a one-off "
                    "message instead.",
                    is_error=True,
                )
            if action in _INTERACTIVE_ACTIONS:
                forwarded = dict(args)
                if action in ("reply", "draft") and not forwarded.get("to"):
                    to = self._to(args)
                    if to:
                        forwarded["to"] = to
                return await self._gmail.execute(call_id, forwarded)
            return ToolResult.text(f"Unknown action '{action}'.", is_error=True)
        except Exception as exc:
            return ToolResult.text(
                f"Email {action} failed: {type(exc).__name__}: {exc}", is_error=True
            )


if __name__ == "__main__":  # smoke check: python email_tool.py
    tool = EmailTool()
    print(tool._act_providers())
