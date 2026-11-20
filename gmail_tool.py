"""Freeda tool for the user's Gmail inbox: read, triage, draft, reply, and send.

Reading, searching, and the recipient lookup are immediate. Anything that
*changes* the mailbox is shown to the user on the approval card first:

  * ``send`` and ``reply`` (``mode="send"``) — the card also asks whether to
    include Freeda's signature, defaulting to off for automated senders;
  * ``apply`` — archive, mark read/unread, star, label, or trash, in one batch.

If no UI is attached the request is denied rather than acted on silently.

Tone is recipient-aware: ``action=recipient`` reports the relationship on file
and a suggested register, and the send card repeats it so a mismatch is easy to
spot. See ``gmail_client.py`` for the one-time OAuth setup.
"""
from __future__ import annotations

import asyncio
import base64
import re
from email.message import EmailMessage
from email.utils import parseaddr
from html import unescape
from typing import Any, Dict, List, Optional

import approvals
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import email_recipients
import email_signature
import gmail_client

# Keep responses small enough to read in a chat turn.
_MAX_RESULTS_CAP = 25
# One approval should not cover an unbounded sweep of the mailbox.
_MAX_BATCH = 50

# op -> (add labels, remove labels) for action=apply.
_APPLY_OPS = {
    "archive": ([], ["INBOX"]),
    "read": ([], ["UNREAD"]),
    "unread": (["UNREAD"], []),
    "star": (["STARRED"], []),
    "unstar": ([], ["STARRED"]),
}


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
    """Best-effort plain text for a message payload."""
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
        "action=search finds messages (Gmail search syntax, e.g. 'is:unread', "
        "'from:alice', 'subject:invoice', 'newer_than:7d'); action=read opens one "
        "message by id; action=thread opens a conversation; action=labels lists "
        "labels; action=profile shows the signed-in address. "
        "Before writing to someone, call action=recipient with their email or name "
        "to get their relationship and the right register (a note to a girlfriend "
        "should not read like one to a colleague, boss, or delivery service). "
        "action=reply answers a message in its thread (mode='draft' or 'send'); "
        "action=draft creates a new draft; action=send sends a new message; "
        "action=apply archives, marks read/unread, stars, labels or trashes known "
        "message ids (op=archive|read|unread|star|unstar|trash|label). "
        "Freeda's signature is added automatically and the send card asks whether "
        "to include it; do not write one yourself. Every send and every apply is "
        "confirmed by the user first."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "search", "read", "thread", "recipient", "labels", "profile",
                    "reply", "draft", "send", "apply",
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
    def _body(raw_body: str, include_signature: bool, register: str = "") -> str:
        """Freeda signs what she sends, unless the user says otherwise.

        A close contact (register ``personal``) gets the warmer sign-off.
        """
        if not include_signature:
            return raw_body.strip()
        return email_signature.text_body(raw_body, register)

    def _register(self, address: str) -> str:
        """The recipient's register, which decides how warm the signature is."""
        info = self._resolve_recipient(address)
        return str((info or {}).get("register") or "")

    def _message(self, body: str, *, to: str, subject: str, cc: str = "",
                 bcc: str = "", in_reply_to: str = "", references: str = "") -> EmailMessage:
        message = EmailMessage()
        message["To"] = to
        if cc:
            message["Cc"] = cc
        if bcc:
            message["Bcc"] = bcc
        message["Subject"] = subject
        if in_reply_to:
            message["In-Reply-To"] = in_reply_to
            message["References"] = references
        message.set_content(body)
        return message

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

    def _label_ids(self, names: List[str]) -> Dict[str, str]:
        """Map label names (case-insensitive) to ids; raise on an unknown name."""
        labels = self._service().users().labels().list(userId="me").execute().get("labels", []) or []
        by_name = {str(lbl.get("name", "")).lower(): lbl.get("id", "") for lbl in labels}
        found: Dict[str, str] = {}
        missing: List[str] = []
        for name in names:
            key = str(name or "").strip().lower()
            if not key:
                continue
            if key in by_name:
                found[str(name).strip()] = by_name[key]
            else:
                missing.append(str(name).strip())
        if missing:
            raise ValueError(
                f"unknown label(s): {', '.join(missing)}. "
                f"Available: {', '.join(sorted(by_name))}"
            )
        return found

    # -- read-only actions -------------------------------------------------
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
            lines.append(_brief(self._get_message(mid, fmt="metadata"), index=i))
        if listing.get("nextPageToken"):
            lines.append("(more results available; narrow the query to see them)")
        return "\n".join(lines)

    def _act_read(self, args: dict) -> str:
        mid = str(args.get("message_id") or "").strip()
        if not mid:
            return "Error: message_id is required for action=read."
        msg = self._get_message(mid, fmt="full")
        payload = msg.get("payload") or {}
        parts = [
            f"From: {_header(payload, 'From')}",
            f"To: {_header(payload, 'To')}",
        ]
        if _header(payload, "Cc"):
            parts.append(f"Cc: {_header(payload, 'Cc')}")
        parts += [
            f"Subject: {_header(payload, 'Subject')}",
            f"Date: {_header(payload, 'Date')}",
            f"Message-ID: {_header(payload, 'Message-ID')}",
        ]
        label_ids = ", ".join(msg.get("labelIds", []) or [])
        if label_ids:
            parts.append(f"Labels: {label_ids}")
        parts.append("")
        parts.append(
            _extract_body(payload)
            or "(no readable text body; it may be an attachment-only message)"
        )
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
            lines += [
                "",
                f"--- {i}. {_header(payload, 'From')} · {_header(payload, 'Date')} "
                f"· id {msg.get('id', '?')} ---",
                f"Subject: {_header(payload, 'Subject')}",
                _extract_body(payload),
            ]
        return "\n".join(lines)

    def _act_recipient(self, args: dict) -> str:
        query = str(args.get("email") or args.get("name") or args.get("query") or "").strip()
        if not query:
            return "Error: give an 'email' or 'name' for action=recipient."
        return email_recipients.as_text(email_recipients.resolve(query))

    def _act_labels(self) -> str:
        labels = self._service().users().labels().list(userId="me").execute().get("labels", []) or []
        names = sorted(str(lbl.get("name", "")) for lbl in labels)
        return "Gmail labels: " + ", ".join(n for n in names if n)

    def _act_profile(self) -> str:
        who = gmail_client.profile().get("emailAddress", "(unknown)")
        return f"Signed in to Gmail as {who}."

    # -- composing ---------------------------------------------------------
    def _resolve_recipient(self, address: str) -> Optional[Dict[str, Any]]:
        try:
            return email_recipients.resolve(address)
        except Exception:  # a lookup must never block a send
            return None

    def _pending(self, *, raw_body: str, to: str, subject: str, thread_id: Optional[str],
                 cc: str = "", bcc: str = "", in_reply_to: str = "",
                 references: str = "", summary: str, signature: Optional[bool]) -> Dict[str, Any]:
        """Everything the approval step needs, with the body built on decision."""
        recipient = self._resolve_recipient(to)
        register = str((recipient or {}).get("register") or "")
        return {
            "summary": summary,
            "to": to,
            "subject": subject,
            "raw_body": raw_body,
            "signature": signature,
            "recipient": recipient,
            "register": register,
            "thread_id": thread_id,
            "build": lambda include: self._message(
                self._body(raw_body, include, register), to=to, subject=subject, cc=cc, bcc=bcc,
                in_reply_to=in_reply_to, references=references,
            ),
        }

    def _act_draft(self, args: dict) -> str:
        to = str(args.get("to") or "").strip()
        raw_body = str(args.get("body") or "")
        if not to or not raw_body:
            return "Error: 'to' and 'body' are required for action=draft."
        signature = args.get("signature")
        include = True if signature is None else bool(signature)
        message = self._message(
            self._body(raw_body, include, self._register(to)), to=to,
            subject=str(args.get("subject") or "(no subject)"),
            cc=str(args.get("cc") or ""), bcc=str(args.get("bcc") or ""),
        )
        created = self._send_or_draft(message, str(args.get("thread_id") or "") or None, send=False)
        draft_id = (created.get("draft") or {}).get("id") or created.get("id")
        note = "with my signature" if include else "without a signature"
        return f"Draft created to {to} (subject '{message['Subject']}', {note}, draft id {draft_id})."

    def _act_reply(self, args: dict) -> tuple[str, Optional[dict]]:
        mid = str(args.get("message_id") or "").strip()
        if not mid:
            return "Error: message_id is required for action=reply.", None
        raw_body = str(args.get("body") or "")
        if not raw_body:
            return "Error: body is required for action=reply.", None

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
        to = str(args.get("to") or orig_addr or orig_from)
        thread_id = str(args.get("thread_id") or original.get("threadId") or "") or None

        if mode == "send":
            return "", self._pending(
                raw_body=raw_body, to=to, subject=subject or "Re:", thread_id=thread_id,
                cc=str(args.get("cc") or ""), bcc=str(args.get("bcc") or ""),
                in_reply_to=msg_id, references=references,
                summary=f"Reply to {orig_from} — subject '{subject or 'Re:'}'",
                signature=args.get("signature"),
            )

        signature = args.get("signature")
        include = True if signature is None else bool(signature)
        message = self._message(
            self._body(raw_body, include, self._register(to)), to=to, subject=subject or "Re:",
            cc=str(args.get("cc") or ""), bcc=str(args.get("bcc") or ""),
            in_reply_to=msg_id, references=references,
        )
        sent = self._send_or_draft(message, thread_id, send=False)
        draft_id = (sent.get("draft") or {}).get("id") or sent.get("id")
        return (
            f"Draft reply created to {to} "
            f"(subject '{message['Subject']}', draft id {draft_id}).",
            None,
        )

    def _compose(self, args: dict) -> tuple[str, Optional[dict]]:
        to = str(args.get("to") or args.get("email") or "").strip()
        raw_body = str(args.get("body") or "")
        if not to or not raw_body:
            return "Error: 'to' and 'body' are required for action=send.", None
        subject = str(args.get("subject") or "(no subject)")
        return "", self._pending(
            raw_body=raw_body, to=to, subject=subject,
            thread_id=str(args.get("thread_id") or "") or None,
            cc=str(args.get("cc") or ""), bcc=str(args.get("bcc") or ""),
            summary=f"Send a new email to {to} — subject '{subject}'",
            signature=args.get("signature"),
        )

    # -- acting on the mailbox --------------------------------------------
    def _apply_targets(self, ids: List[str]) -> List[dict]:
        out = []
        for mid in ids:
            try:
                out.append(self._get_message(mid, fmt="metadata"))
            except Exception as exc:
                out.append({"id": mid, "payload": {}, "snippet": f"(lookup failed: {exc})"})
        return out

    def _run_apply(self, args: dict, op: str) -> tuple[str, str, Optional[str]]:
        """Validate an apply request. Returns (summary, card body, error)."""
        ids = [str(x).strip() for x in (args.get("message_ids") or []) if str(x).strip()]
        if not ids:
            return "", "", "Error: message_ids is required for action=apply."
        if len(ids) > _MAX_BATCH:
            return "", "", (
                f"Error: {len(ids)} messages is more than the {_MAX_BATCH} I will "
                "change in one approval; narrow the list."
            )
        if op == "label":
            add = list(args.get("labels") or [])
            remove = list(args.get("remove_labels") or [])
            if not add and not remove:
                return "", "", "Error: give 'labels' and/or 'remove_labels' for op=label."
            detail = f"add {add or '[]'}, remove {remove or '[]'}"
        else:
            detail = op

        targets = self._apply_targets(ids)
        lines = [f"{len(ids)} message(s) → {detail}", ""]
        lines += [_brief(msg) for msg in targets]
        summary = f"{op.capitalize()} {len(ids)} message(s)" + (
            f" ({detail})" if op == "label" else ""
        )
        return summary, "\n".join(lines), None

    def _execute_apply(self, args: dict, op: str) -> str:
        ids = [str(x).strip() for x in (args.get("message_ids") or []) if str(x).strip()]
        svc = self._service().users()
        if op == "trash":
            for mid in ids:
                svc.messages().trash(userId="me", id=mid).execute()
            return f"Moved {len(ids)} message(s) to Trash (recoverable from Gmail)."
        if op == "label":
            add = self._label_ids(list(args.get("labels") or []))
            remove = self._label_ids(list(args.get("remove_labels") or []))
            svc.messages().batchModify(userId="me", body={
                "ids": ids,
                "addLabelIds": list(add.values()),
                "removeLabelIds": list(remove.values()),
            }).execute()
            return (
                f"Updated labels on {len(ids)} message(s)"
                f" (added: {list(add) or 'none'}; removed: {list(remove) or 'none'})."
            )
        add_labels, remove_labels = _APPLY_OPS[op]
        ids_map = self._label_ids(add_labels + remove_labels)
        add_ids = [ids_map[name] for name in add_labels]
        remove_ids = [ids_map[name] for name in remove_labels]
        svc.messages().batchModify(userId="me", body={
            "ids": ids, "addLabelIds": add_ids, "removeLabelIds": remove_ids,
        }).execute()
        done = {
            "archive": "Archived",
            "read": "Marked read",
            "unread": "Marked unread",
            "star": "Starred",
            "unstar": "Unstarred",
        }[op]
        return f"{done} {len(ids)} message(s)."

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
            if action == "recipient":
                return ToolResult.text(await asyncio.to_thread(self._act_recipient, args))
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
                return await self._confirm_send(action, pending)

            if action == "apply":
                return await self._confirm_apply(args)

            return ToolResult.text(f"Unknown action '{action}'.", is_error=True)
        except Exception as exc:
            return ToolResult.text(
                f"Gmail {action} failed: {type(exc).__name__}: {exc}", is_error=True
            )

    async def _confirm_send(self, action: str, pending: dict) -> ToolResult:
        """Ask before sending, and ask separately about the signature."""
        recipient = pending.get("recipient") or {}
        explicit = pending["signature"]
        recommended = recipient.get("signature_recommended", True)

        if explicit is None:
            include = bool(recommended)
            if include:
                options = [{"id": "plain", "label": "Send without signature"}]
                approve_label = "Send with signature"
                question = "Send this? Use the second button to leave my signature off."
            else:
                options = [{"id": "signed", "label": "Include my signature"}]
                approve_label = "Send"
                question = (
                    "Send this? This looks like an automated sender, so I left my "
                    "signature off."
                )
        else:
            include = bool(explicit)
            options = []
            approve_label = "Send"
            question = "Send this?"

        meta = [{"label": "Account", "value": "Gmail", "icon": "mail"}]
        if pending.get("thread_id"):
            meta.append({"label": "Thread", "value": str(pending["thread_id"])[:24], "icon": "git-branch"})
        if recipient:
            meta.append({
                "label": "Recipient",
                "value": email_recipients.describe(recipient)[:80] or pending["to"][:80],
                "icon": "user",
            })

        signature_note = (
            "My signature is included." if include else "No signature."
        )
        preview = (
            f"To: {pending['to']}\nSubject: {pending['subject']}\n\n"
            f"{self._body(pending['raw_body'], include, pending.get('register', ''))}\n\n[{signature_note}]"
        )

        decision = await asyncio.to_thread(
            approvals.request_approval,
            title="Freeda wants to send an email",
            message=pending["summary"],
            code=preview,
            meta=meta,
            question=question,
            approve_label=approve_label,
            deny_label="Cancel",
            kind="gmail_send",
            options=options,
        )
        if not decision.approved:
            return ToolResult.text(f"Not sent: {decision.reason}.")
        if decision.option == "plain":
            include = False
        elif decision.option == "signed":
            include = True

        message = await asyncio.to_thread(pending["build"], include)
        result = await asyncio.to_thread(
            self._send_or_draft, message, pending["thread_id"], True
        )
        ending = "with my signature" if include else "without a signature"
        return ToolResult.text(f"Email sent (id {result.get('id', '?')}, {ending}).")

    async def _confirm_apply(self, args: dict) -> ToolResult:
        op = str(args.get("op") or "").strip().lower()
        if op not in set(_APPLY_OPS) | {"trash", "label"}:
            return ToolResult.text(
                "Error: op must be one of " + ", ".join(sorted(set(_APPLY_OPS) | {"trash", "label"})),
                is_error=True,
            )
        summary, card, error = await asyncio.to_thread(self._run_apply, args, op)
        if error:
            return ToolResult.text(error, is_error=True)

        decision = await asyncio.to_thread(
            approvals.request_approval,
            title="Freeda wants to change your mailbox",
            message=summary,
            code=card,
            meta=[{"label": "Account", "value": "Gmail", "icon": "mail"},
                  {"label": "Action", "value": op, "icon": "mail-open"}],
            question="Should I go ahead?",
            approve_label="Do it",
            deny_label="Cancel",
            kind="gmail_apply",
        )
        if not decision.approved:
            return ToolResult.text(f"Nothing changed: {decision.reason}.")
        result = await asyncio.to_thread(self._execute_apply, args, op)
        return ToolResult.text(result)


if __name__ == "__main__":  # smoke check: python gmail_tool.py
    tool = GmailTool()
    print("ready" if tool._ready else f"not ready — {tool._hint}")
