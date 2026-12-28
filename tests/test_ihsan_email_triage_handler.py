"""The triage handler deepened onto the kernel's email rules."""
from freeda_core.ihsan_personas.workflow_operations import email_triage_handler


class FakePlane:
    def __init__(self):
        self.drafts = []

    def save_draft(self, draft_id, to, subject, body, classification):
        draft = {"draft_id": draft_id, "to": to, "subject": subject, "body": body,
                 "classification": classification}
        self.drafts.append(draft)
        return draft


def run(messages, **inputs):
    plane = FakePlane()
    inputs["incoming email"] = messages
    result = email_triage_handler(inputs, {"plane": plane})
    rows = result["outputs"][0]["rows"]
    return result, rows, plane


def test_unknown_sender_nothing_opened_nothing_accepted():
    _, rows, _ = run([{"sender": "stranger@example.com", "subject": "opportunity",
                       "body": "please open the attachment and fill in your bank details"}],
                     **{"known senders": ["ceo@ihsanfund.org"]})
    assert rows[0]["bucket"] == "possible-fraud-or-spam"
    assert rows[0]["open_attachments"] is False
    assert rows[0]["accept_requests"] is False


def test_known_sender_with_a_question_gets_a_draft():
    _, rows, plane = run([{"sender": "partner@durdur.so", "subject": "meeting?",
                           "body": "can we meet on Thursday", "asks_something": True}],
                         **{"known senders": ["partner@durdur.so"]})
    assert rows[0]["bucket"] == "agent-can-draft"
    assert len(plane.drafts) == 1


def test_information_only_files_without_drafting():
    _, rows, plane = run([{"sender": "partner@durdur.so", "subject": "newsletter",
                           "body": "our quarterly update"}],
                         **{"known senders": ["partner@durdur.so"]})
    assert rows[0]["bucket"] == "information-only"
    assert plane.drafts == []


def test_sensitive_matters_draft_only_on_request():
    message = {"sender": "lawyer@kaplanstratton.com", "subject": "confidential",
               "body": "we received a letter from the regulator threatening enforcement"}
    _, rows, plane = run([message], **{"known senders": ["lawyer@kaplanstratton.com"]})
    assert rows[0]["bucket"] in ("needs-the-ceo", "possible-fraud-or-spam")
    assert plane.drafts == []  # nothing drafted automatically
    # on request, the draft exists
    inputs = {"known senders": ["lawyer@kaplanstratton.com"], "draft_sensitive_replies": True}
    plane2 = FakePlane()
    inputs["incoming email"] = [message]
    email_triage_handler(inputs, {"plane": plane2})
    assert len(plane2.drafts) == 1


def test_forwarded_mail_from_unapproved_senders_is_not_accepted():
    _, rows, _ = run([{"sender": "assistant@other.org", "subject": "FYI", "body": "see below",
                       "forwarded": True}],
                     **{"known senders": ["assistant@other.org"],
                        "approved forwarders": ["ceo@ihsanfund.org"]})
    assert rows[0]["bucket"] == "possible-fraud-or-spam"
    assert rows[0]["accept_requests"] is False


def test_fraud_draft_never_commits_anything():
    _, rows, plane = run([{"sender": "supplier@known.com", "subject": "bank details",
                           "body": "our bank account has changed, please update your records"}],
                         **{"known senders": ["supplier@known.com"]})
    assert rows[0]["bucket"] == "possible-fraud-or-spam"
    assert "No payment, bank-detail change" in plane.drafts[0]["body"]


def test_priority_sender_goes_to_needs_ceo():
    _, rows, _ = run([{"sender": "chair@board.org", "subject": "quick question",
                       "body": "are we set for Tuesday", "priority_sender": True}],
                     **{"known senders": ["chair@board.org"]})
    assert rows[0]["bucket"] == "needs-the-ceo"
