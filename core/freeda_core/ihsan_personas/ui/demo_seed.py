"""The demo seed: visibly synthetic content over real machinery.

Everything here exists so the demo server shows a working product without a
live Microsoft 365 or ERP behind it. The seeds are labelled examples, the
machinery they exercise is the real thing — the scan, the chase cadence, the
portal records that mutate when a click posts.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from ..daily_loop import DailyLoop
from ..items import Item

def build_demo_loop(state_root: Path | str, today: date) -> DailyLoop:
    """A seeded loop for the demo — clearly synthetic, visibly real machinery."""
    loop = DailyLoop(state_root)
    if not loop.items():
        loop.add_item(Item(item_id="demo-payment", function="my-office", type_label="approval",
                           title="Supplier payment — vetting evidence attached", urgency="critical",
                           needs_ceo=True, consulted=["the Chief of Staff"],
                           explanation="Vetting clears. Waiting on your review before it can be prepared.",
                           source="Payments · Payments to approve",
                           attachments=[("Trade licence — Rafiq General Trading", 1),
                                        ("Bank account confirmation", 1),
                                        ("Invoice 1147", 2)],
                           draft_text=("Payment preparation — for your approval.\n\n"
                                       "Payee: Rafiq General Trading LLC (vetted — trade licence and "
                                       "bank confirmation attached to the vetting file).\n"
                                       "Amount: AED 84,200 — office fit-out invoice 1147, approved "
                                       "budget line.\n"
                                       "On your approval this is prepared for entry at the bank; the "
                                       "maker enters it and two signatories release. The agent never "
                                       "touches the bank.")))
        loop.add_item(Item(item_id="demo-message", function="governance", type_label="message",
                           title="Message from the audit chair", urgency="important", needs_ceo=True,
                           explanation="A question about the audit timetable. Draft reply ready.",
                           source="Board portal · Messages",
                           draft_text=("To: [Audit chair]\n"
                                       "Subject: The audit timetable\n\n"
                                       "Dear Mariam,\n\nThank you for the question on the timetable. "
                                       "The audit committee meets on the first Tuesday of February; "
                                       "the fieldwork dates the firm proposed fit inside that window. "
                                       "I will confirm the exact week once the chair's diary settles.\n\n"
                                       "Kind regards")))
        loop.add_item(Item(item_id="demo-deadline", function="investments", type_label="deadline",
                           title="Fisheries memo — IC meets Thursday", urgency="routine",
                           needs_ceo=True, due=today,
                           explanation="Screening note complete. Risk: medium.",
                           source="Projects · In pipeline"))
        # what she is waiting on — the same awaited replies the commitments
        # page chases, so the two surfaces never disagree
        loop.add_item(Item(item_id="demo-waiting-accounts", function="governance", type_label="deadline",
                           title="[Partner]: audited accounts", status="waiting-on",
                           due=today + timedelta(days=1),
                           explanation="Asked December 18 — the chase sequence is running.",
                           source="Commitments and follow-ups"))
        loop.add_item(Item(item_id="demo-waiting-report", function="investments", type_label="deadline",
                           title="[Consultant]: site report for [project]", status="waiting-on",
                           due=today + timedelta(days=1),
                           explanation="Due with the due-diligence pack — being chased.",
                           source="Commitments and follow-ups"))
    return loop



def demo_roster():
    """The portal roster as the spec lists it — eight members, their scopes
    the kernel's. Every portal page answers its access questions through this."""
    from ..portal_access import Member, PortalRoster
    roster = PortalRoster()
    for name, role in (("[Board chair]", "board-chair"), ("[Treasurer]", "treasurer"),
                       ("Ibrahim Lethome", "sharia-lead"), ("[IC chair]", "ic-chair"),
                       ("[Board member]", "member"), ("Degan Ali", "ceo"),
                       ("[Adeso CFO]", "adeso-cfo"), ("Kaplan & Stratton", "company-secretary")):
        roster.add(Member(name=name, role=role, active=True, signed_in=True))
    return roster


def demo_access_member(name: str = "[Board member]"):
    for member in demo_roster().members:
        if member.name == name:
            return member
    return demo_roster().members[0]


def demo_member(chair: bool = False):
    from .surfaces.portal import MemberContext
    return MemberContext(name="[Board chair]" if chair else "[Board member name]",
                         groups=("board",), is_chair=chair,
                         papers_read=3, papers_total=6, unread_messages=4)


_PORTAL_RECORDS: dict = {}


def portal_records() -> dict:
    """The demo portal's live records: one resolution and one chair queue,
    created once and mutated by the signing and approving posts — a click
    changes the record, and the next render shows it changed."""
    if "resolution" not in _PORTAL_RECORDS:
        from ..resolutions import demo_resolution
        from ..chair_queue import demo_queue
        _PORTAL_RECORDS["resolution"] = demo_resolution()
        _PORTAL_RECORDS["chair_queue"] = demo_queue()
        from ..declarations import Declaration, Interest
        declaration = Declaration(member="You", year=2027)
        declaration.interests.append(Interest(category="Directorships",
                                              detail="[Company], director · Livestock trading"))
        _PORTAL_RECORDS["declaration"] = declaration
    return _PORTAL_RECORDS
