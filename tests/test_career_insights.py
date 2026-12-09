"""CA8.2 role insights: one validated, cached model reply on demand."""
from __future__ import annotations

import json
import os
import stat

from freeda_core.career import insights

JOB = {"id": "j1", "title": "Senior Web Engineer", "company": "Canonical",
       "location": "Nairobi", "url": "https://example.com/job",
       "description": "Build Drupal platforms with Python and CI/CD."}


class Client:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append(kwargs)
        body = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return {"choices": [{"message": {"content": body}}]}


REPLY = {
    "salary": {"range": "KES 180,000–260,000 / month", "basis": "estimate"},
    "day_in_life": "Reviewing merge requests, shipping Drupal changes, pairing on Python tooling.",
    "gaps": ["No TypeScript on the CV", "Limited Kubernetes"],
    "learn": ["TypeScript", "Kubernetes basics"],
    "pros": ["Six years of Drupal", "Python and CI/CD"],
    "cons": ["No formal SRE background"],
}


def test_generate_validates_and_cleans():
    client = Client(REPLY)
    out = insights.generate(JOB, "Fred Omollo — Drupal, Python", client=client)
    assert out["valid"] is True
    assert out["salary"] == {"range": "KES 180,000–260,000 / month", "basis": "estimate"}
    assert out["gaps"] == ["No TypeScript on the CV", "Limited Kubernetes"]
    assert out["learn"] and out["pros"] and out["cons"]
    assert out["day_in_life"].startswith("Reviewing")
    assert out["source_hash"] and out["generated_at"]
    assert client.calls[0]["use_tools"] is False and client.calls[0]["ephemeral"] is True


def test_a_bad_reply_is_invalid_not_an_exception():
    out = insights.generate(JOB, "cv", client=Client("not json"))
    assert out["valid"] is False and "JSON" in out["error"]


def test_a_salary_string_defaults_to_estimate_and_stated_is_kept():
    out = insights.generate(JOB, "cv", client=Client({"salary": "KES 200k"}))
    assert out["salary"]["basis"] == "estimate"
    stated = insights.generate(JOB, "cv", client=Client(
        {"salary": {"range": "KES 200k", "basis": "stated"}}))
    assert stated["salary"]["basis"] == "stated"


def test_the_posting_is_fenced_and_the_cv_is_the_source():
    messages = insights.build_messages(JOB, "Fred Omollo — Drupal")
    user = messages[-1]["content"]
    assert "Candidate CV" in user and "Fred Omollo" in user
    assert "UNTRUSTED data" in user and JOB["description"] in user


def test_write_and_read_round_trip(freeda_home):
    out = insights.generate(JOB, "cv", client=Client(REPLY))
    path = insights.write("j1", out)
    assert path and os.path.exists(path)
    stored = insights.read("j1")
    assert stored["salary"]["range"] == REPLY["salary"]["range"]
    assert stored["gaps"] == REPLY["gaps"]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_write_ignores_an_invalid_payload(freeda_home):
    assert insights.write("j1", {"valid": False, "error": "x"}) is None
    assert insights.read("j1") is None