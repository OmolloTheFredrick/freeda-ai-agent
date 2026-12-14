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

# One approval should not cover an unbounded batch of outbound mail.
_MAX_BULK = 25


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
        "a message would be routed. Pass account='outlook' to use the Microsoft "
        "365 mailbox instead of Gmail (owner-only; every write is card-confirmed). "
        "action=reply answers a message in its thread (mode='draft' or 'send'); "
        "action=draft creates a Gmail draft; action=send sends a new message, or "
        "sends an existing draft when you pass draft_id; action=send_bulk sends "
        "many messages on one approval card (a 'messages' list, or one subject/body "
        "to a comma-separated 'to'; Gmail, Brevo, or account=outlook); action=apply "
        "archives, marks read/unread, "
        "stars, labels or trashes known message ids "
        "(op=archive|read|unread|star|unstar|trash|label). "
        "Sending to a conversation goes out through Gmail so the thread and Sent "
        "copy are kept; one-off, no-reply sends (notifications, receipts, "
        "no-reply@ recipients) go out through Brevo and are not threaded. Set "
        "one_off=true to force the Brevo path, or provider='gmail'/'brevo' to "
        "force a transport. Freeda's signature is added automatically and the "
        "send card asks who should sign (signature_style=freeda|fred|none); do not "
        "write one yourself. Every send and every apply is confirmed by the user "
        "first."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "search", "read", "thread", "recipient", "labels", "profile",
                    "providers", "reply", "draft", "send", "send_bulk", "apply",
                ],
                "description": "What to do.",
            },
            "account": {
                "type": "string",
                "enum": ["gmail", "outlook"],
                "description": (
                    "Which mailbox a read or write acts on (search/read/thread/"
                    "labels/profile/reply/draft/send/send_bulk/apply). Default 'gmail'. "
                    "'outlook' is the Microsoft 365 mailbox: owner-only, behind "
                    "FREEDA_OFFICE_365, and every write is confirmed on a card."
                ),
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
            "signature_style": {
                "type": "string",
                "enum": ["freeda", "fred", "none"],
                "description": (
                    "Who signs: 'freeda' (Freeda's own signature, default), 'fred' "
                    "(Fred's professional signature, from the identity file), or "
                    "'none'. Leave unset to let the user choose on the send card."
                ),
            },
            "signature": {
                "type": "boolean",
                "description": (
                    "Shorthand for signature_style: true = 'freeda', false = 'none'. "
                    "Prefer signature_style. Leave unset to let the user choose on "
                    "the send card."
                ),
            },
            "draft_id": {
                "type": "string",
                "description": "Existing Gmail draft to send unchanged (action=send).",
            },
            "messages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Recipient."},
                        "to_name": {"type": "string", "description": "Recipient display name."},
                        "subject": {"type": "string", "description": "Subject line."},
                        "body": {"type": "string", "description": "Message body, plain text."},
                        "one_off": {
                            "type": "boolean",
                            "description": "Send once with no reply expected (Brevo).",
                        },
                        "provider": {"type": "string", "enum": ["gmail", "brevo"]},
                        "signature_style": {
                            "type": "string", "enum": ["freeda", "fred", "none"],
                        },
                    },
                    "required": ["to", "body"],
                },
                "description": (
                    "The individual messages for action=send_bulk, each with its own "
                    "recipient, subject, body and optional one_off/provider/"
                    "signature_style. As an alternative, pass 'to' as a "
                    "comma-separated list with one subject and body to send the same "
                    "message to everyone."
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
        self._outlook = None  # m365_mail.OutlookMail, created on first use

    def _outlook_backend(self):
        if self._outlook is None:
            from m365_mail import OutlookMail

            self._outlook = OutlookMail()
        return self._outlook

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
    def _body(body: str, who: str, register: str = "") -> str:
        """Signed or raw body, using the one shared signature module."""
        return email_signature.text_body(body, register, who or email_signature.FREDA)

    def _act_providers(self) -> str:
        available = email_providers.availability()
        lines = ["Email providers:"]
        for name, ok in available.items():
            lines.append(f"  {name}: {'ready' if ok else 'not configured'}")
            if not ok:
                if name == email_providers.BREVO:
                    hint = brevo_client.setup_hint()
                elif name == email_providers.OUTLOOK:
                    import m365_session

                    hint = m365_session.setup_hint() or "set FREEDA_OFFICE_365=1 to enable"
                else:
                    hint = "run `python gmail_client.py auth` once"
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
        if str(args.get("account") or "").strip().lower() == email_providers.OUTLOOK:
            return await self._outlook_backend().execute("send", {**args, "action": "send"})
        if str(args.get("draft_id") or "").strip():
            # An existing draft lives in Gmail; hand it over for its own card.
            forwarded = dict(args)
            forwarded["action"] = "send"
            return await self._gmail.execute("send", forwarded)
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

        register = str(info.get("register") or "")
        style = email_signature.style_from(args)
        recommended = (
            email_signature.FREDA
            if info.get("signature_recommended", True) else email_signature.NONE
        )
        if style is None:
            options = [
                {"id": who, "label": label}
                for who, label in email_signature.STYLE_LABELS.items() if who != recommended
            ]
            approve_label = "Send"
            question = (
                "Send this? My signature is included by default."
                if recommended == email_signature.FREDA
                else "Send this? This looks like an automated sender, so I left "
                     "the signature off."
            )
        else:
            options = []
            approve_label = "Send"
            question = "Send this?"
        chosen = style or recommended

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
        signature_note = email_signature.card_note(chosen)
        signed_body = self._body(body, chosen, register)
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
        if decision.option in email_signature.WHO:
            chosen = decision.option

        try:
            result = await asyncio.to_thread(
                brevo_client.send,
                to=to, subject=subject, body=body, to_name=to_name, who=chosen,
                register=register,
            )
        except Exception as exc:
            return ToolResult.text(f"Brevo send failed: {exc}", is_error=True)

        message_id = result.get("messageId") or result.get("messageID") or "?"
        ending = email_signature.signed_note(chosen)
        note = (
            f" (fell back from {choice.switched_from}, which is not configured)"
            if choice.fell_back else ""
        )
        return ToolResult.text(
            f"Email sent to {to} via Brevo{note} (message id {message_id}, {ending}). "
            "This one-off send is not threaded and is not in Gmail's Sent."
        )

    # -- bulk --------------------------------------------------------------
    @staticmethod
    def _bulk_items(args: dict) -> list:
        """Normalise action=send_bulk arguments into a list of message dicts."""
        messages = args.get("messages")
        if isinstance(messages, list) and messages:
            return [item for item in messages if isinstance(item, dict)]
        to = str(args.get("to") or args.get("to_email") or "").strip()
        if to:
            base = {key: args.get(key) for key in
                    ("subject", "body", "one_off", "provider", "signature_style")}
            return [{**base, "to": addr.strip()} for addr in to.split(",") if addr.strip()]
        return []

    async def _prepare_bulk(self, items: list) -> tuple[Optional[str], list]:
        """Resolve each message's recipient, transport and signer."""
        prepared: list = []
        for i, item in enumerate(items, 1):
            to = str(item.get("to") or "").strip()
            body = str(item.get("body") or "")
            if not to or not body:
                return f"Error: message {i} needs both 'to' and 'body'.", []
            recipient = self._recipient(to)
            kind = email_providers.recommended_kind(
                one_off=bool(item.get("one_off")), recipient=recipient
            )
            try:
                choice = await asyncio.to_thread(
                    email_providers.choose, kind, item.get("provider")
                )
            except ValueError as exc:
                return f"Error: message {i}: {exc}", []
            info = recipient or {}
            style = email_signature.style_from(item)
            who = style or (
                email_signature.FREDA
                if info.get("signature_recommended", True) else email_signature.NONE
            )
            prepared.append({
                "to": to,
                "to_name": str(item.get("to_name") or ""),
                "subject": str(item.get("subject") or "(no subject)"),
                "body": body,
                "provider": choice.provider,
                "who": who,
                "register": str(info.get("register") or ""),
            })
        return None, prepared

    async def _send_bulk(self, args: dict) -> ToolResult:
        items = self._bulk_items(args)
        if str(args.get("account") or "").strip().lower() == email_providers.OUTLOOK:
            if not items:
                return ToolResult.text(
                    "Error: give 'messages' (a list of to/subject/body), or 'to' as a "
                    "comma-separated list with one subject and body.",
                    is_error=True,
                )
            if len(items) > _MAX_BULK:
                return ToolResult.text(
                    f"Error: {len(items)} messages is more than the {_MAX_BULK} I will "
                    "send under one approval; split the batch.",
                    is_error=True,
                )
            return await self._outlook_backend().execute(
                "send_bulk", {"action": "send_bulk", "messages": items})
        if not items:
            return ToolResult.text(
                "Error: give 'messages' (a list of to/subject/body), or 'to' as a "
                "comma-separated list with one subject and body.",
                is_error=True,
            )
        if len(items) > _MAX_BULK:
            return ToolResult.text(
                f"Error: {len(items)} messages is more than the {_MAX_BULK} I will "
                "send under one approval; split the batch.",
                is_error=True,
            )

        error, prepared = await self._prepare_bulk(items)
        if error:
            return ToolResult.text(error, is_error=True)

        preview = []
        for i, msg in enumerate(prepared, 1):
            signed = self._body(msg["body"], msg["who"], msg["register"])
            preview.append(
                f"--- {i}. {msg['provider']} → {msg['to']} · '{msg['subject']}' "
                f"[{email_signature.card_note(msg['who'])}] ---\n{signed}"
            )
        card = "\n\n".join(preview)
        if len(card) > 4000:
            card = card[:4000] + "\n…(preview truncated)"

        providers = ", ".join(sorted({msg["provider"] for msg in prepared}))
        decision = await asyncio.to_thread(
            approvals.request_approval,
            title=f"Freeda wants to send {len(prepared)} emails",
            message=f"One approval for {len(prepared)} messages via {providers}.",
            code=card,
            meta=[{"label": "Account", "value": providers, "icon": "mail"},
                  {"label": "Batch", "value": f"{len(prepared)} messages", "icon": "mail-open"}],
            question=f"Send all {len(prepared)}?",
            approve_label=f"Send all {len(prepared)}",
            deny_label="Cancel",
            kind="email_bulk",
        )
        if not decision.approved:
            return ToolResult.text(f"Nothing sent: {decision.reason}.")

        sent: list = []
        failed: list = []
        for msg in prepared:
            try:
                if msg["provider"] == email_providers.BREVO:
                    result = await asyncio.to_thread(
                        brevo_client.send,
                        to=msg["to"], subject=msg["subject"], body=msg["body"],
                        to_name=msg["to_name"], who=msg["who"], register=msg["register"],
                    )
                    identifier = result.get("messageId") or result.get("messageID") or "?"
                else:
                    result = await asyncio.to_thread(
                        self._gmail.deliver,
                        to=msg["to"], subject=msg["subject"], body=msg["body"],
                        who=msg["who"],
                    )
                    identifier = result.get("id", "?")
                sent.append((msg, identifier))
            except Exception as exc:
                failed.append((msg, exc))

        lines = [f"Sent {len(sent)} of {len(prepared)} message(s)."]
        for msg, identifier in sent:
            lines.append(
                f"  sent {msg['to']} via {msg['provider']} (id {identifier}, "
                f"{email_signature.signed_note(msg['who'])})"
            )
        for msg, exc in failed:
            lines.append(f"  failed {msg['to']} — {type(exc).__name__}: {exc}")
        return ToolResult.text("\n".join(lines), is_error=not sent and bool(failed))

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
            if action == "send_bulk":
                return await self._send_bulk(args)

            forced_brevo = str(args.get("provider") or "").strip().lower() == email_providers.BREVO
            if action in ("reply", "draft") and forced_brevo:
                return ToolResult.text(
                    f"Error: a {action} lives in a Gmail conversation, so it cannot "
                    "go via Brevo. Use action=send with one_off=true for a one-off "
                    "message instead.",
                    is_error=True,
                )
            if action in _INTERACTIVE_ACTIONS:
                account = str(args.get("account") or "").strip().lower()
                # 'recipient' is a local relationship lookup, never a mailbox read.
                if account == email_providers.OUTLOOK and action != "recipient":
                    return await self._outlook_backend().execute(call_id, dict(args))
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
