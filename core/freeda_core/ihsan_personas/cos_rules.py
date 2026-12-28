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


# --- row 11: the two-stage board-paper escalation -----------------------------------

def board_paper_two_stage(*, paper_received: bool, due_date_passed: bool,
                          days_before_meeting: int) -> dict:
    """CoS §11 row 11: missing on its due date is Important; still missing at
    14 days before the meeting is Critical. Two severities, two moments —
    the escalation ladder exists so that nothing jumps straight to red or
    quietly stays amber forever."""
    if paper_received:
        return {"severity": None}
    if days_before_meeting <= 14:
        return {"severity": "critical", "escalate_to": "ceo",
                "reason": "two weeks out with a paper missing is a governance failure in the making"}
    if due_date_passed:
        return {"severity": "important", "escalate_to": "cos",
                "reason": "past its due date — chased and reported, not yet critical"}
    return {"severity": "watch"}


# --- row 4: the late paper is chased and reported ------------------------------------

def chase_late_paper(paper: dict, *, today: str) -> dict:
    """A late paper is chased with the author and reported in the same breath —
    chasing without reporting hides the lateness; reporting without chasing
    is just noise."""
    late = bool(paper.get("due")) and str(paper["due"]) < today and not paper.get("received")
    if not late:
        return {"late": False}
    return {"late": True, "chase": {"to": paper.get("author", ""), "paper": paper.get("title", "")},
            "report": {"severity": "important", "what": f"{paper.get('title', '')} late since {paper.get('due')}"},
            "rule": "chased and reported together, always"}


# --- row 14: urgent member messages ---------------------------------------------------

def handle_member_message(message: dict) -> dict:
    """An urgent message from a board member reaches the CEO as a Needs-you
    item labelled Message — on the phone too. The draft reply is written but
    waits for approval; reading is instant, replying is hers."""
    urgent = bool(message.get("urgent"))
    if not urgent:
        return {"needs_you": False, "queue": "messages"}
    return {"needs_you": True, "label": "Message", "surfaces": ["home", "phone"],
            "draft_reply": {"status": "waits-for-approval", "sends": False},
            "rule": "she reads it the same hour; the reply is hers to send"}
