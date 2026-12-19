"""Which transport should carry an email, and why.

Freeda can send two ways, and they are not interchangeable:

  * ``gmail`` — the *interactive* path. The message is threaded, saved to Sent,
    and replies come back into the same conversation. Correct whenever the mail
    belongs to a conversation, is a reply, or is written to Fred directly.
  * ``brevo`` — the *one-off* path. Fire-and-forget: not threaded, not saved to
    Sent, no reply expected. Correct for notifications, receipts, and machine
    recipients like ``no-reply@``.

This module is the single place that decision lives, so both the tool and its
tests agree. It is pure policy: no HTTP, no API calls, only ``*_client``
readiness checks.
"""
from __future__ import annotations

from typing import Any, Dict, NamedTuple, Optional

from freeda_app.integrations import brevo_client
from freeda_app.integrations import gmail_client

GMAIL = "gmail"
BREVO = "brevo"
#: Outlook (Microsoft 365) is a read-only interactive mailbox for now; it is not
#: a send transport yet, so it is not in ``PROVIDERS``.
OUTLOOK = "outlook"
PROVIDERS = (GMAIL, BREVO)

# interactive = part of a conversation; one_off = fire-and-forget.
INTERACTIVE = "interactive"
ONE_OFF = "one_off"
KINDS = (INTERACTIVE, ONE_OFF)


class Choice(NamedTuple):
    """The transport to use, with a human-readable reason."""

    provider: str
    kind: str
    reason: str
    # Set when the requested or preferred provider was unavailable and we fell
    # back to the other one. Empty otherwise.
    switched_from: str = ""

    @property
    def fell_back(self) -> bool:
        return bool(self.switched_from)


def availability() -> Dict[str, bool]:
    """Which transports are configured right now."""
    from freeda_app.integrations import m365_session

    return {
        GMAIL: gmail_client.is_configured(),
        BREVO: brevo_client.is_configured(),
        OUTLOOK: m365_session.enabled() and m365_session.available(),
    }


def _default_for(kind: str) -> str:
    return BREVO if kind == ONE_OFF else GMAIL


def recommended_kind(
    *, one_off: bool = False, is_reply: bool = False,
    recipient: Optional[Dict[str, Any]] = None,
) -> str:
    """The kind the *content* implies, before any explicit provider is applied.

    A reply is always interactive. An explicit ``one_off`` wins. Otherwise a
    recipient that resolves to an automated/transactional address — the ones
    ``email_recipients`` marks as a bad fit for a signature — is a one-off.
    """
    if is_reply:
        return INTERACTIVE
    if one_off:
        return ONE_OFF
    info = recipient or {}
    if info and not info.get("signature_recommended", True) and info.get("register") == "transactional":
        return ONE_OFF
    return INTERACTIVE


def choose(
    kind: str = INTERACTIVE,
    provider: Optional[str] = None,
    available: Optional[Dict[str, bool]] = None,
) -> Choice:
    """Pick a transport.

    An explicit ``provider`` is honoured when it is configured. If it is not,
    the kind's default provider is used instead and ``switched_from`` records
    the substitution, so the caller can tell the user rather than fail silently.
    Raises ``ValueError`` for an unknown provider or an unconfigured default.
    """
    kind = kind if kind in KINDS else INTERACTIVE
    available = availability() if available is None else available

    if provider is not None:
        provider = str(provider).strip().lower()
        if provider not in PROVIDERS:
            raise ValueError(
                f"unknown provider '{provider}'; expected one of {', '.join(PROVIDERS)}"
            )
        if available.get(provider):
            return Choice(provider, kind, _reason(provider, kind))
        fallback = _default_for(kind)
        if fallback != provider and available.get(fallback):
            return Choice(
                fallback, kind,
                f"{provider} is not configured, so this goes out via {fallback}",
                switched_from=provider,
            )
        raise ValueError(
            f"{provider} is not configured and no other provider can send "
            f"a {kind} message"
        )

    preferred = _default_for(kind)
    if available.get(preferred):
        return Choice(preferred, kind, _reason(preferred, kind))
    other = BREVO if preferred == GMAIL else GMAIL
    if available.get(other):
        return Choice(
            other, kind,
            f"{preferred} is not configured, so this goes out via {other}",
            switched_from=preferred,
        )
    raise ValueError("no email provider is configured (neither Gmail nor Brevo)")


def _reason(provider: str, kind: str) -> str:
    if provider == GMAIL:
        return "Gmail: keeps the thread and Sent copy, so replies stay together"
    return "Brevo: one-off send, not threaded and no reply expected"


def describe(choice: Choice) -> str:
    """One line for a card or a tool result."""
    if choice.fell_back:
        return f"{choice.provider} (fell back from {choice.switched_from})"
    return f"{choice.provider} ({choice.kind.replace('_', '-')})"
