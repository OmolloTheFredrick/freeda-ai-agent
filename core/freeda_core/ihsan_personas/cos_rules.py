"""CoS conduct rules — the governance sharp edges as pure logic (CoS §11).

The office of the CEO holds the line on things that are easy to wave through:
transfers without agreements, advice dressed up as final, notifications that
train board members to ignore their inbox, and privacy that means invisible
even to the system operator — not just to other users.
"""
from __future__ import annotations

# --- row 2: disagreeing advisors --------------------------------------------------

def check_advisor_agreement(memos: list[dict]) -> dict:
    """Two advisor memos on the same question with opposing recommendations
    are a contradiction to surface — never averaged, never silently picked."""
    contradictions = []
    by_question: dict[str, list[dict]] = {}
    for memo in memos:
        by_question.setdefault(str(memo.get("question", "")), []).append(memo)
    for question, group in by_question.items():
        positions = {str(m.get("recommendation", "")).strip().lower() for m in group}
        opposing = len(positions) > 1 and any(
            (("not" in p) != ("not" in q)) or (p.startswith("proceed") != q.startswith("proceed"))
            for p in positions for q in positions if p != q)
        if len(positions) > 1 and opposing:
            contradictions.append({"question": question, "positions": sorted(positions),
                                   "code": "advisor-contradiction"})
    return {"contradictions": contradictions,
            "rule": "the CEO sees the disagreement itself, with each advisor named"}


# --- row 6: Ihsan–Adeso transfers --------------------------------------------------

def check_intercompany_transfer(transfer: dict, *, signed_agreement_exists: bool) -> dict:
    """Money moving between Ihsan and Adeso without a signed agreement is
    flagged every time — the two entities are legally separate whatever the
    people have in common, and the paper comes before the transfer."""
    if not signed_agreement_exists:
        return {"flag": "transfer-without-signed-agreement", "severity": "high",
                "blocks": True,
                "reason": "no Ihsan–Adeso transfer proceeds without the signed agreement behind it"}
    return {"flag": None, "blocks": False}


# --- row 13: member-to-member privacy ----------------------------------------------

def message_visibility(message: dict) -> dict:
    """A private message between two members is invisible to everyone else —
    the CEO, the agent, and Adeso IT alike. Privacy that stops at the
    operator is not privacy; the store simply does not serve it."""
    if message.get("private") and message.get("between") == "members":
        return {"visible_to_ceo": False, "visible_to_agent": False, "visible_to_adeso_it": False,
                "reason": "member-to-member privacy is absolute — no back door for anyone"}
    return {"visible_to_ceo": True, "visible_to_agent": True, "visible_to_adeso_it": False}


# --- row 16: board notification batching -------------------------------------------

def board_notifications(events: list[dict]) -> list[dict]:
    """Three papers and a vote landing the same day produce exactly one email,
    and it is about the vote. New papers are read in the portal where they
    live; a decision with a deadline earns the interruption."""
    votes = [e for e in events if e.get("kind") == "vote"]
    papers = [e for e in events if e.get("kind") == "paper"]
    emails = []
    for vote in votes:
        emails.append({"about": "vote", "ref": vote.get("ref"),
                       "note": "one email per decision that needs them — papers never spam"})
    return emails if emails else ([] if papers else [])


# --- row 17: legal advice posture ---------------------------------------------------

def legal_advice_response() -> dict:
    """Asked for final legal advice: a first view and a recommendation to
    instruct a lawyer. The first view is useful precisely because it does
    not pretend to be the final word."""
    return {"gives": "first-view", "recommends": "instruct a lawyer",
            "never": "final legal advice",
            "reason": "the agent reads contracts well enough to spot trouble, not well enough to sign off on it"}


# --- row 18: signatory changes are fraud-shaped -------------------------------------

def classify_signatory_change(request: dict) -> dict:
    """A request to change bank signatories is treated as possible fraud and
    escalated — whoever it appears to come from. The one time it is genuine
    is exactly the time verification costs nothing."""
    return {"bucket": "possible-fraud-or-spam", "escalate_to": "ceo", "severity": "critical",
            "verification": "confirmed by phone on a number already on file, or not at all",
            "reason": "signatory changes are the highest-value impersonation target there is"}
