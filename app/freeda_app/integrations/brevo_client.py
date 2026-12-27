"""Brevo transport: the one-off sender.

Brevo is Freda's *fire-and-forget* path. It is right for a notification, a
receipt, or any message where continuity does not matter: the send is not
threaded, does not land in Gmail's Sent folder, and the tool does not wait for a
reply. Use ``gmail_client`` (via ``gmail_tool``) when the message belongs to a
conversation, because that path keeps the thread and the Sent copy.

Configuration comes from the environment, matching ``email_tool``'s old
behaviour: ``BREVO_API_KEY`` and ``BREVO_SENDER_EMAIL`` (``BREVO_SENDER_NAME``
defaults to ``Freeda``). ``is_configured`` and ``setup_hint`` mirror
``gmail_client`` so callers can report readiness instead of raising.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

import requests

from freeda_app.integrations import email_signature

API_URL = "https://api.brevo.com/v3/smtp/email"
TIMEOUT = 30


def api_key() -> str:
    return (os.environ.get("BREVO_API_KEY") or "").strip()


def sender_email() -> str:
    return (os.environ.get("BREVO_SENDER_EMAIL") or "").strip()


def sender_name() -> str:
    return (os.environ.get("BREVO_SENDER_NAME") or "Freeda").strip() or "Freeda"


def is_configured() -> bool:
    """True when both the API key and the sender address are present."""
    return bool(api_key() and sender_email())


def setup_hint() -> str:
    """A short, actionable reason the Brevo path cannot run yet."""
    missing = [
        name
        for name, value in (("BREVO_API_KEY", api_key()), ("BREVO_SENDER_EMAIL", sender_email()))
        if not value
    ]
    if missing:
        return (
            "Brevo is not set up yet: set "
            + " and ".join(missing)
            + " in the environment (see .env.example)."
        )
    return ""


def send(*, to: str, subject: str, body: str, to_name: str = "", signed: Optional[bool] = None,
         who: str = email_signature.FREDA, register: str = "") -> Dict[str, Any]:
    """Send one message and return Brevo's response (``messageId`` included).

    ``who`` picks the signer (see ``email_signature``): Freeda, Fred, or nobody.
    ``register`` picks the warmth of Freeda's wording. ``signed`` is the older
    shorthand, still accepted (true = ``freeda``, false = ``none``). Raises
    ``RuntimeError`` when Brevo is unconfigured or rejects the message, so the
    caller can surface a single, readable error line.
    """
    if not is_configured():
        raise RuntimeError(setup_hint())

    if signed is not None:
        who = email_signature.FREDA if signed else email_signature.NONE

    payload = {
        "sender": {"name": sender_name(), "email": sender_email()},
        "to": [{"email": to, "name": to_name or to}],
        "subject": subject,
        "htmlContent": email_signature.html_body(body, register, who),
    }
    response = requests.post(
        API_URL,
        headers={
            "accept": "application/json",
            "api-key": api_key(),
            "content-type": "application/json",
        },
        json=payload,
        timeout=TIMEOUT,
    )
    if response.status_code not in (200, 201, 202):
        raise RuntimeError(
            f"Brevo returned {response.status_code}: {response.text[:300]}"
        )
    try:
        return response.json()
    except ValueError:
        return {}
