"""Career apply: two approval cards, the allowlist, approved values only.

Everything runs against a fake browser and a fake asker; no Playwright is
imported and no card reaches a real UI (the sink only answers ``has_sink``).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import approvals
import career_browser
import career_tools
from freeda_core import access, career
from freeda_core.career import profile as prof, store, tailor

CV = """Fred Omollo
Senior Backend Engineer, Acme (2019-2024)
- Cut p95 latency by 40%
Skills: Python, Postgres
"""

LEVER = "https://jobs.lever.co/acme/senior-backend"
LINKEDIN = "https://www.linkedin.com/jobs/view/12345"

FIELDS = [
    {"id": "first_name", "label": "First name", "type": "text", "required": True},
    {"id": "last_name", "label": "Last name", "type": "text", "required": True},
    {"id": "email", "label": "Email", "type": "email", "required": True},
    {"id": "phone", "label": "Phone", "type": "tel", "required": False},
    {"id": "city", "label": "City", "type": "text", "required": False},
    {"id": "resume", "label": "Resume/CV", "type": "file", "required": True},
    {"id": "password", "label": "Password", "type": "password", "required": False},
    {"id": "visa", "label": "Do you require visa sponsorship?", "type": "text", "required": True},
]
BUTTONS = [{"id": "submit", "label": "Submit application"}]


class FakeBrowser:
    """The narrow interface the flow uses; deliberately has no ``evaluate``."""

    def __init__(self, url=LEVER, fields=None, buttons=None):
        self.posting_url = url
        self._fields = FIELDS if fields is None else fields
        self._buttons = BUTTONS if buttons is None else buttons
        self.calls: list[tuple] = []
        self.opened = False
        self.closed = False

    def open(self):
        self.opened = True
        self.calls.append(("open",))
        return self

    def goto(self, url):
        if not career_browser.domain_allowed(url, self.posting_url):
            raise PermissionError("off-allowlist")
        self.calls.append(("goto", url))
        return url

    def snapshot_fields(self):
        self.calls.append(("snapshot_fields",))
        return [dict(f) for f in self._fields]

    def snapshot_buttons(self):
        self.calls.append(("snapshot_buttons",))
        return [dict(b) for b in self._buttons]

    def fill(self, field_id, value):
        self.calls.append(("fill", field_id, value))

    def upload(self, field_id, file):
        self.calls.append(("upload", field_id, str(file)))

    def check(self, field_id):
        self.calls.append(("check", field_id))

    def screenshot(self, path):
        Path(path).write_text("png", encoding="utf-8")
        self.calls.append(("screenshot", str(path)))
        return str(path)

    def submit(self, button_id):
        self.calls.append(("submit", button_id))

    def close(self):
        self.closed = True
        self.calls.append(("close",))

    def fills(self):
        return {c[1]: c[2] for c in self.calls if c[0] in ("fill", "upload")}


class FakeAsker:
    """Answers the cards in order; records every request."""

    def __init__(self, *decisions):
        self.decisions = list(decisions)
        self.requests: list[approvals.ApprovalRequest] = []

    def __call__(self, request):
        self.requests.append(request)
        approved, option, answers = self.decisions.pop(0)
        return approvals.ApprovalDecision(bool(approved), "approved" if approved else "declined",
                                          "ui", option, answers or {})


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    monkeypatch.setenv("FREEDA_CAREER_APPLY", "1")


@pytest.fixture
def ui(monkeypatch):
    """A sink that only proves a UI exists (it does not answer the fake cards)."""
    monkeypatch.setattr(approvals.BROKER, "_sinks", [lambda payload: True])


def _tailored(job_id, url=LEVER):
    draft = {"cv_md": "Acme — Senior Backend Engineer\nSkills: Python",
             "cover_md": "Dear Acme,\nSincerely, Fred",
             "check": {"ok": True, "flagged": []}}
    tailor.save(store.get(job_id), draft)
    store.set_state(job_id, "tailored")


@pytest.fixture
def job(freeda_home):
    prof.write_cv(CV)
    prof.write_prefs({"contact": {"name": "Fred Omollo", "email": "fred@example.com",
                                  "phone": "+254700000000", "location": "Nairobi",
                                  "links": ["https://github.com/fred"]}})
    outcome = store.upsert({"url": LEVER, "title": "Senior Backend Engineer",
                            "company": "Acme", "location": "Nairobi"})
    store.set_score(outcome["id"], 80, ["python"])
    _tailored(outcome["id"])
    return store.get(outcome["id"])


# ------------------------------------------------------------------ allowlist
def test_off_allowlist_url_is_refused():
    assert career_browser.domain_allowed("https://evil.example.com/x", LEVER) is False
    browser = career_browser.CareerBrowser(LEVER)
    with pytest.raises(PermissionError):
        browser.goto("https://evil.example.com/x")   # refused before any page is touched


def test_the_posting_and_its_ats_are_allowed():
    assert career_browser.domain_allowed(LEVER, LEVER) is True
    assert career_browser.domain_allowed("https://boards.greenhouse.io/acme/jobs/1", LEVER) is True
    assert career_browser.is_ats("https://jobs.ashbyhq.com/acme/1") is True
    assert career_browser.domain_allowed("https://acme.com/apply", LEVER) is False


def test_linkedin_is_excluded():
    assert career_browser.is_excluded(LINKEDIN) is True
    assert career_browser.is_excluded(LEVER) is False


# ------------------------------------------------------------------- no evaluate
def test_there_is_no_evaluate_action():
    assert not hasattr(career_browser.CareerBrowser, "evaluate")
    assert "evaluate" not in dir(career_browser.CareerBrowser)
    tool = career_tools.CareerApplyTool()
    assert tool.parameters["properties"]["action"]["enum"] == ["start", "status", "cancel"]


# ------------------------------------------------------------ approved values
def test_values_come_only_from_approved_sources():
    values = {"name": "Fred Omollo", "email": "fred@example.com",
              "phone": "+254700000000", "location": "Nairobi",
              "links": ["https://github.com/fred"]}
    files = {"cv": "/tmp/cv.md"}
    plan = career_browser.plan_fill(FIELDS, values, files)
    filled = {row["field_id"]: row["value"] for row in plan["fill"]}
    assert filled["first_name"] == "Fred" and filled["last_name"] == "Omollo"
    assert filled["email"] == "fred@example.com"
    assert filled["phone"] == "+254700000000"
    assert filled["city"] == "Nairobi"
    assert filled["resume"] == "/tmp/cv.md"
    # Nothing is guessed: the password is never filled and the visa question is blank.
    assert "password" not in filled
    assert any(row["field_id"] == "password" for row in plan["skip"])
    assert any(row["field_id"] == "visa" and row["required"] for row in plan["blank"])


def test_a_non_contact_question_is_left_blank():
    plan = career_browser.plan_fill(
        [{"id": "salary", "label": "Expected salary", "type": "text", "required": True}],
        {"name": "x"}, {})
    assert plan["fill"] == [] and plan["blank"][0]["field_id"] == "salary"


# ----------------------------------------------------------- profile contact
def test_contact_prefs_merge_and_clean(freeda_home):
    prof.write_prefs({"contact": {"name": "  Fred   Omollo ", "email": "f@example.com",
                                  "links": ["https://a", "https://b", "https://a"]}})
    contact = prof.contact()
    assert contact["name"] == "Fred Omollo"
    assert contact["links"] == ["https://a", "https://b"]
    summary = prof.contact_summary()
    assert summary["email"] is True and summary["phone"] is False


# ------------------------------------------------------------------ the flow
def test_card1_denied_opens_no_browser(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((False, "", None))
    result = career_browser.start(job["id"], browser=browser, ask=asker, notify=lambda n: None)
    assert result["status"] == "denied"
    assert browser.opened is False and browser.calls == []
    assert store.get(job["id"])["state"] == "tailored"   # unchanged


def test_card2_denied_never_submits(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((True, "fill", None), (False, "", None))
    result = career_browser.start(job["id"], browser=browser, ask=asker, notify=lambda n: None)
    assert result["status"] == "filled"
    assert not any(c[0] == "submit" for c in browser.calls)
    assert store.get(job["id"])["state"] == "tailored"
    assert career_browser.live(job["id"]) is True    # left open for the owner
    career_browser.cancel(job["id"])


def test_submit_after_both_cards(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((True, "fill", None), (True, "", None))
    notices: list[dict] = []
    result = career_browser.start(job["id"], browser=browser, ask=asker, notify=notices.append)
    assert result["status"] == "submitted" and result["filled"] >= 5
    assert ("submit", "submit") in browser.calls
    assert browser.closed is True
    assert store.get(job["id"])["state"] == "applied"
    written = json.loads((career.root() / "applications" / job["id"] / "fill.json").read_text())
    assert written["submitted"] is True and written["screenshots"]
    assert notices and notices[0]["label"].startswith("Application submitted")


def test_the_first_card_names_the_files(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((False, "", None))
    career_browser.start(job["id"], browser=browser, ask=asker, notify=lambda n: None)
    message = asker.requests[0].message
    assert "cv.md" in message and "cover.md" in message
    assert asker.requests[0].kind == "career_apply"
    assert {opt["id"] for opt in asker.requests[0].options} == {"fill", "open"}


def test_card_answers_override_the_profile(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((True, "fill", {"phone": "+254711111111"}), (True, "leave", None))
    career_browser.start(job["id"], browser=browser, ask=asker, notify=lambda n: None)
    assert browser.fills()["phone"] == "+254711111111"
    career_browser.cancel(job["id"])


def test_linkedin_is_opened_but_never_filled_or_submitted(freeda_home, ui):
    prof.write_cv(CV)
    outcome = store.upsert({"url": LINKEDIN, "title": "Engineer", "company": "Acme",
                            "location": "Remote"})
    _tailored(outcome["id"], LINKEDIN)
    browser = FakeBrowser(url=LINKEDIN)
    asker = FakeAsker((True, "open", None))
    result = career_browser.start(outcome["id"], browser=browser, ask=asker, notify=lambda n: None)
    assert result["status"] == "opened"
    assert not any(c[0] in ("fill", "upload", "check", "submit") for c in browser.calls)
    assert asker.requests[0].options == [{"id": "open", "label": "Open only"}]
    career_browser.cancel(outcome["id"])


def test_an_unattended_context_is_refused(job, monkeypatch):
    monkeypatch.setattr(approvals.BROKER, "_sinks", [])
    browser = FakeBrowser()
    asker = FakeAsker((True, "fill", None))
    result = career_browser.start(job["id"], browser=browser, ask=asker, notify=lambda n: None)
    assert result["status"] == "unattended"
    assert browser.opened is False and asker.requests == []


def test_a_job_that_is_not_tailored_is_refused(freeda_home, ui):
    outcome = store.upsert({"url": LEVER, "title": "Engineer", "company": "Acme"})
    result = career_browser.start(outcome["id"], browser=FakeBrowser(),
                                  ask=FakeAsker(), notify=lambda n: None)
    assert result["status"] == "not_ready"


def test_status_and_cancel(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((True, "fill", None), (True, "leave", None))
    career_browser.start(job["id"], browser=browser, ask=asker, notify=lambda n: None)
    shown = career_browser.status(job["id"])
    assert shown["status"] == "filled" and shown["open"] is True
    assert career_browser.cancel(job["id"]) is True
    assert career_browser.status(job["id"])["open"] is False


# ------------------------------------------------------------------- the tool
def _tool(action, **args):
    tool = career_tools.CareerApplyTool()
    return __import__("asyncio").run(tool.execute("c1", {"action": action, **args}))


def _text(result):
    return result.content[0]["text"] if result.content else ""


def test_the_tool_refuses_without_the_apply_flag(job, monkeypatch, ui):
    monkeypatch.setenv("FREEDA_CAREER_APPLY", "0")
    assert _tool("start", job_id=job["id"]).is_error is True


def test_a_non_owner_is_refused(job, ui):
    partner = access.Principal(id="partner", name="Partner", kind="human",
                               role="partner", surface="phone", auth="token")
    with access.use(partner):
        assert _tool("start", job_id=job["id"]).is_error is True


def test_the_flag_gates_registration(monkeypatch):
    import agent

    def names(mode: str) -> set[str]:
        found, modules, _skipped = agent.discover_tools()
        tools, _left = agent.select_tools(found, modules, mode=mode)
        return {t.name for t in tools}

    monkeypatch.setenv("FREEDA_CAREER_APPLY", "0")
    assert "career_apply" not in names("work")
    monkeypatch.setenv("FREEDA_CAREER_APPLY", "1")
    assert "career_apply" in names("work")
    assert "career_apply" not in names("chat")
