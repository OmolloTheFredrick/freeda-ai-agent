"""Career tailoring: the fact check, the drafted files, the untrusted posting."""
from __future__ import annotations

import asyncio
import json
import os
import stat

import pytest

from freeda_app.integrations import career_tools
from freeda_core import access, career
from freeda_core.career import profile as prof, store, tailor

CV = """Fred Omollo
Senior Backend Engineer, Acme (2019-2024)
- Cut p95 latency by 40%
- B.Sc Computer Science, University of Nairobi (2015)
Skills: Python, Postgres, Kubernetes
"""

GOOD_CV_MD = ("Acme — Senior Backend Engineer (2019-2024)\n"
              "- Reduced p95 latency by 40% using Postgres.\n"
              "B.Sc Computer Science (2015)\nSkills: Python, Kubernetes")
GOOD_COVER = ("Dear Acme,\nI am applying for the Senior Backend Engineer role. "
              "I cut p95 latency by 40% at Acme with Python and Postgres.\nSincerely, Fred")
BAD_CV_MD = "Google — Staff Engineer (2011-2013)\n- Grew revenue 300%\nPh.D Computer Science"

POSTING = {"url": "https://jobs.lever.co/acme/abc", "title": "Senior Backend Engineer",
           "company": "Acme", "location": "Nairobi"}


class FakeClient:
    def __init__(self, payload: str):
        self.payload = payload
        self.calls: list[dict] = []

    async def achat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        return {"choices": [{"message": {"content": self.payload}}], "route": "fake"}


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")


@pytest.fixture
def job(freeda_home):
    prof.write_cv(CV)
    prof.write_prefs({"titles": ["Backend Engineer"], "threshold": 50})
    outcome = store.upsert(POSTING)
    store.set_score(outcome["id"], 80, ["python"])
    return store.get(outcome["id"])


# ------------------------------------------------------------------ fact check
def test_the_check_passes_a_reordered_draft():
    assert tailor.check(GOOD_CV_MD, CV)["ok"] is True
    assert tailor.check(GOOD_COVER, CV, allow="Acme Senior Backend Engineer")["ok"] is True


def test_the_check_flags_invented_facts():
    result = tailor.check(BAD_CV_MD, CV)
    assert result["ok"] is False
    joined = "; ".join(result["flagged"])
    assert "2011 (year)" in joined and "2013 (year)" in joined
    assert "300% (percentage)" in joined
    assert "Ph.D (degree)" in joined
    assert "Google (term)" in joined and "Staff (term)" in joined


def test_a_sentence_opening_verb_is_not_a_claim():
    assert tailor.check("Reduced costs and Improved delivery.", CV + " reduced improved")["ok"] is True


# ---------------------------------------------------------------- the drafting
def test_documents_land_in_the_application_folder(job):
    client = FakeClient(json.dumps({"cv_md": GOOD_CV_MD, "cover_md": GOOD_COVER}))
    draft = asyncio.run(tailor.draft_documents(job, CV, client=client))
    assert draft["valid"] is True and draft["check"]["ok"] is True
    written = tailor.save(job, draft)

    folder = career.root() / "applications" / job["id"]
    assert folder.is_dir()
    for name in ("job.json", "cv.md", "cover.md", "check.json"):
        path = folder / name
        assert path.is_file(), name
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    snapshot = json.loads((folder / "job.json").read_text())
    assert snapshot["id"] == job["id"] and snapshot["url"].endswith("/abc")
    assert written["cv.md"].endswith("cv.md")


def test_the_call_has_no_tools_and_the_posting_is_fenced(job):
    client = FakeClient(json.dumps({"cv_md": GOOD_CV_MD, "cover_md": ""}))
    asyncio.run(tailor.draft_documents(job, CV, client=client, cover=False))
    call = client.calls[0]
    assert call["use_tools"] is False and call["ephemeral"] is True
    assert call["tier"] == "main"
    user = call["messages"][1]["content"]
    assert "UNTRUSTED" in user and "```" in user
    assert "Senior Backend Engineer at Acme" in user


def test_an_invented_draft_is_not_marked_tailored(job):
    client = FakeClient(json.dumps({"cv_md": BAD_CV_MD, "cover_md": ""}))
    draft = asyncio.run(tailor.draft_documents(job, CV, client=client))
    assert draft["check"]["ok"] is False
    assert tailor.passed(job["id"]) is False


# ---------------------------------------------------------------------- tool
def _tool(action: str, **args):
    tool = career_tools.CareerTailorTool()
    return asyncio.run(tool.execute("c1", {"action": action, **args}))


def _text(result) -> str:
    return result.content[0]["text"] if result.content else ""


def _patch_client(monkeypatch, client) -> None:
    """Route the tool's drafting through a fake client."""
    real = tailor.draft_documents

    async def fake(row, cv, *, client=None, tier=tailor.TIER):
        return await real(row, cv, client=client_obj, tier=tier)

    client_obj = client
    monkeypatch.setattr(tailor, "draft_documents", fake)


def test_the_tool_drafts_and_shows(job, monkeypatch):
    _patch_client(monkeypatch, FakeClient(json.dumps({"cv_md": GOOD_CV_MD, "cover_md": GOOD_COVER})))
    said = _text(_tool("draft", job_id=job["id"]))
    assert "fact check passed" in said
    assert store.get(job["id"])["state"] == "tailored"
    shown = _text(_tool("show", job_id=job["id"]))
    assert "check passed" in shown and "Senior Backend Engineer" in shown


def test_the_tool_reports_flags_without_marking_tailored(job, monkeypatch):
    _patch_client(monkeypatch, FakeClient(json.dumps({"cv_md": BAD_CV_MD, "cover_md": ""})))
    said = _text(_tool("draft", job_id=job["id"]))
    assert "flagged" in said and "Ph.D" in said
    assert store.get(job["id"])["state"] != "tailored"


def test_the_tool_needs_a_job_and_refuses_without_the_flag(job, monkeypatch, freeda_home):
    assert "No job" in _text(_tool("draft", job_id="nope"))
    assert _tool("draft", job_id="").is_error is True
    monkeypatch.setenv("FREEDA_CAREER", "0")
    assert _tool("draft", job_id=job["id"]).is_error is True


def test_a_non_owner_is_refused(job):
    partner = access.Principal(id="partner", name="Partner", kind="human",
                               role="partner", surface="phone", auth="token")
    with access.use(partner):
        assert _tool("draft", job_id=job["id"]).is_error is True
    assert not (career.root() / "applications" / job["id"]).exists()


def test_generic_cover_words_are_not_flagged():
    cover = "Dear Canonical Hiring Team,\nI am applying. Sincerely, Fred"
    assert tailor.check(cover, CV, allow="Canonical Senior Web Engineer")["ok"] is True


def test_a_possessive_of_an_allowed_word_is_not_flagged():
    cover = "Canonical's platform is a strong match. Sincerely, Fred"
    assert tailor.check(cover, CV, allow="Canonical Senior Web Engineer")["ok"] is True


def test_a_possessive_that_is_in_the_cv_is_not_flagged():
    cv = "Ingenious Women's Initiative, Griffith University"
    assert tailor.check("Griffith University (Ingenious Women's Initiative)", cv)["ok"] is True


def test_draft_passes_the_stored_description(freeda_home):
    captured = {}

    class _Client:
        async def achat(self, messages, **kwargs):
            captured["messages"] = messages
            return {"choices": [{"message": {"content": json.dumps(
                {"cv_md": "a", "cover_md": "b"})}}], "route": "fake"}

    job = {**POSTING, "id": "j1", "description": "UNIQUE_DESC_MARKER requires Kubernetes"}
    asyncio.run(tailor.draft_documents(job, CV, client=_Client(), cover=False))
    assert "UNIQUE_DESC_MARKER" in captured["messages"][-1]["content"]


# ----------------------------------------------------- editing job-local drafts
def test_write_draft_stays_job_local_and_recheck_keeps_tailored(job, freeda_home):
    tailor.save(job, {"cv_md": GOOD_CV_MD, "cover_md": GOOD_COVER,
                      "check": {"ok": True, "flagged": []}})
    store.set_state(job["id"], "tailored")
    out = tailor.write_draft(job["id"], "cv.md", GOOD_CV_MD)
    assert out["name"] == "cv.md" and out["chars"] > 0
    assert prof.read_cv() == CV            # the master CV is never touched
    verdict = tailor.recheck(job["id"])
    assert verdict["ok"] is True and verdict["state"] == "tailored"


def test_recheck_flags_an_edited_draft_and_drops_the_state(job, freeda_home):
    tailor.save(job, {"cv_md": GOOD_CV_MD, "cover_md": GOOD_COVER,
                      "check": {"ok": True, "flagged": []}})
    store.set_state(job["id"], "tailored")
    tailor.write_draft(job["id"], "cv.md", BAD_CV_MD)
    verdict = tailor.recheck(job["id"])
    assert verdict["ok"] is False and verdict["flagged"]
    assert verdict["state"] == "shortlisted"
    assert tailor.passed(job["id"]) is False


def test_write_draft_rejects_an_unknown_name(job, freeda_home):
    with pytest.raises(ValueError):
        tailor.write_draft(job["id"], "master.md", "x")
