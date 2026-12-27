"""The Gmail tool's spec as data: description and parameter schema.

Extracted from ``gmail_tool`` so the tool module stays under the file-length
cap; the class binds these verbatim.
"""

_MAX_RESULTS_CAP = 25

DESCRIPTION = (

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
        "action=send with draft_id sends an existing draft as stored. "
        "Freeda's signature is added automatically and the send card asks who "
        "should sign it; do not write one yourself. Every send and every apply is "
        "confirmed by the user first."
)

PARAMETERS = {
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
