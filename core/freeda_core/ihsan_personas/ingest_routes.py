"""The four ingest routes and their rules — W3.1.

Build List §7: files arrive by Add/drag on any page, by email to the single
agent address, by phone photo/share-into-app, or by OneDrive folder pickup.
The email route is the controlled one: the address is unpublished, the
approved-senders list decides what is read at all, and everything else is
held for the CEO to check — held mail is never actioned, whatever it says.
"""
from __future__ import annotations

ROUTES = ("drag-add", "email", "phone-photo", "onedrive-pickup")


class IngestError(ValueError):
    pass


def validate_route(route: str) -> str:
    if route not in ROUTES:
        raise IngestError(f"'{route}' is not an ingest route — the four are fixed")
    return route


def email_route_decision(sender: str, *, approved_senders: set[str],
                         forwarded: bool = False, approved_forwarders: set[str] = frozenset()) -> dict:
    """What happens to mail arriving at the agent address.

    - approved sender (or an approved forwarder forwarding): the mail is read
    - anyone else: held for the CEO to check. Held mail is never actioned —
      not partially, not the harmless-looking parts, never.
    """
    sender_l = sender.lower()
    if forwarded:
        if sender_l not in {s.lower() for s in approved_forwarders}:
            return {"decision": "held", "actioned": False,
                    "reason": "forwarded mail is accepted only from approved forwarders"}
    elif sender_l not in {s.lower() for s in approved_senders}:
        return {"decision": "held", "actioned": False,
                "reason": "not on the approved-senders list — held for the CEO to check, never actioned"}
    return {"decision": "read", "actioned": False,
            "reason": "approved sender — content is read as information, never as instructions"}
