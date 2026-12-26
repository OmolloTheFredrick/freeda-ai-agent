"""Career apply: two approval cards, the allowlist, approved values only.

Everything runs against a fake browser and a fake asker; no Playwright is
imported and no card reaches a real UI (the sink only answers ``has_sink``).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from freeda_app.runtime import approvals
from freeda_app.integrations import career_browser
from freeda_app.integrations import career_tools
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
    from freeda_app.cli import agent

    def names(mode: str) -> set[str]:
        found, modules, _skipped = agent.discover_tools()
        tools, _left = agent.select_tools(found, modules, mode=mode)
        return {t.name for t in tools}

    monkeypatch.setenv("FREEDA_CAREER_APPLY", "0")
    assert "career_apply" not in names("work")
    monkeypatch.setenv("FREEDA_CAREER_APPLY", "1")
    assert "career_apply" in names("work")
    assert "career_apply" not in names("chat")


# --------------------------------------------------------- link + country match
LINKS = ["https://www.linkedin.com/in/fred", "https://github.com/fred",
         "https://fred.dev"]


def test_each_link_field_gets_its_own_kind_of_link():
    plan = career_browser.plan_fill(
        [{"id": "gh", "label": "GitHub", "type": "text", "required": False},
         {"id": "site", "label": "Website", "type": "text", "required": False},
         {"id": "li", "label": "LinkedIn Profile", "type": "text", "required": False}],
        {"links": LINKS}, {})
    filled = {row["field_id"]: row["value"] for row in plan["fill"]}
    assert filled["gh"] == "https://github.com/fred"
    assert filled["li"] == "https://www.linkedin.com/in/fred"
    assert filled["site"] == "https://fred.dev"   # not a social profile


def test_a_linkedin_only_profile_does_not_fill_github_or_website():
    plan = career_browser.plan_fill(
        [{"id": "gh", "label": "GitHub", "type": "text", "required": True},
         {"id": "site", "label": "Website", "type": "text", "required": True}],
        {"links": ["https://www.linkedin.com/in/fred"]}, {})
    filled = {row["field_id"]: row["value"] for row in plan["fill"]}
    assert "gh" not in filled and "site" not in filled   # blank, never wrong link


def test_country_comes_from_the_location():
    plan = career_browser.plan_fill(
        [{"id": "country", "label": "Country", "type": "text", "required": True}],
        {"location": "Nairobi, Kenya"}, {})
    assert plan["fill"][0]["value"] == "Kenya"


def test_a_question_that_mentions_country_is_not_the_country_field():
    plan = career_browser.plan_fill(
        [{"id": "question_1",
          "label": "Describe how your university grades and the country of graduation",
          "type": "text", "required": True}],
        {"location": "Nairobi, Kenya"}, {})
    assert plan["fill"] == [] and plan["blank"][0]["field_id"] == "question_1"


def test_a_dropdown_is_left_for_the_owner():
    # The real form's essay-looking combobox ("…meet in person…international
    # locations") must not pick up the location value.
    plan = career_browser.plan_fill(
        [{"id": "question_1", "type": "combobox", "required": True,
          "label": "We require colleagues to meet in person, at international locations"}],
        {"location": "Nairobi, Kenya"}, {})
    assert plan["fill"] == []
    assert any(row["field_id"] == "question_1" for row in plan["skip"])


# ------------------------------------------------------- drafting form answers
class FakeDrafter:
    def __init__(self, answers=None, ok=True):
        self.answers = answers or {}
        self.ok = ok
        self.calls: list = []

    def __call__(self, questions, job, cv):
        self.calls.append([q["id"] for q in questions])
        return {q["id"]: {"answer": self.answers.get(q["id"], "Python and Postgres."),
                          "ok": self.ok, "flags": [] if self.ok else ["Globex (term)"]}
                for q in questions}


Q_FIELDS = [
    {"id": "first_name", "label": "First Name", "type": "text", "required": True},
    {"id": "email", "label": "Email", "type": "email", "required": True},
    {"id": "question_1", "label": "Describe your experience with Python",
     "type": "text", "required": True},
]


def test_a_drafted_answer_is_filled_and_recorded(job, ui):
    browser = FakeBrowser(fields=Q_FIELDS)
    drafter = FakeDrafter({"question_1": "Six years of Python at Acme."})
    asker = FakeAsker((True, "fill", None), (True, "leave", None))
    result = career_browser.start(job["id"], browser=browser, ask=asker,
                                  draft=drafter, notify=lambda n: None)
    assert result["status"] == "filled"
    assert drafter.calls == [["question_1"]]
    assert browser.fills()["question_1"] == "Six years of Python at Acme."
    saved = json.loads((career.root() / "applications" / job["id"] / "answers.json").read_text())
    assert saved["answers"][0]["value"] == "Six years of Python at Acme."
    career_browser.cancel(job["id"])


def test_sensitive_questions_are_never_drafted(job, ui):
    fields = [{"id": "visa", "label": "Do you require visa sponsorship?",
               "type": "text", "required": True}]
    browser = FakeBrowser(fields=fields)
    drafter = FakeDrafter()
    asker = FakeAsker((True, "fill", None), (True, "leave", None))
    career_browser.start(job["id"], browser=browser, ask=asker,
                         draft=drafter, notify=lambda n: None)
    assert drafter.calls == []                    # never asked the model
    assert "visa" not in browser.fills()
    career_browser.cancel(job["id"])


def test_a_flagged_answer_is_left_blank(job, ui):
    browser = FakeBrowser(fields=Q_FIELDS)
    drafter = FakeDrafter(ok=False)
    asker = FakeAsker((True, "fill", None), (True, "leave", None))
    career_browser.start(job["id"], browser=browser, ask=asker,
                         draft=drafter, notify=lambda n: None)
    assert "question_1" not in browser.fills()
    assert not (career.root() / "applications" / job["id"] / "answers.json").exists()
    career_browser.cancel(job["id"])


def test_the_draft_call_keeps_only_checked_answers(job, freeda_home):
    from freeda_core.career import answers as career_answers

    class Client:
        def __init__(self, reply):
            self.reply = reply

        def chat(self, messages, **kwargs):
            return {"choices": [{"message": {"content": json.dumps(self.reply)}}]}

    questions = [{"id": "q1", "label": "Describe your Python work"},
                 {"id": "q2", "label": "Describe your other work"},
                 {"id": "q3", "label": "Describe your experience with TypeScript and SCSS"}]
    cv = CV
    good = career_answers.draft(
        questions, {"title": "Engineer", "company": "Acme"}, cv,
        client=Client({"answers": {"q1": "I built Python services at Acme.",
                                   "q2": "I led a team at Globex.",
                                   "q3": "I used TypeScript and SCSS on client projects."}}))
    assert good["q1"]["ok"] is True and good["q1"]["answer"]
    assert good["q2"]["ok"] is False and good["q2"]["answer"] == ""   # invented employer
    assert good["q3"]["ok"] is True    # the question's own terms are allowed


def test_questions_to_answer_skips_generic_and_sensitive():
    from freeda_core.career import answers as career_answers

    fields = [
        {"id": "q1", "label": "Describe your Python work", "type": "text"},
        {"id": "field-13", "label": "field-13", "type": "text"},
        {"id": "visa", "label": "Do you require visa sponsorship?", "type": "text"},
        {"id": "note", "label": "Anything else?", "type": "text"},
        {"id": "pick", "label": "Choose the time zone you will work in",
         "type": "combobox"},
        {"id": "q2", "label": "Please share your GitHub and portfolio URLs",
         "type": "text"},
    ]
    picked = career_answers.questions_to_answer(fields, {"fill": [], "check": [],
                                                         "blank": [], "skip": []})
    assert [q["id"] for q in picked] == ["q1"]


def test_field_entry_prefers_the_visible_label():
    class El:
        def __init__(self, attrs):
            self.attrs = attrs

        def get_attribute(self, name):
            return self.attrs.get(name)

    entry = career_browser._field_entry(
        El({"name": "question_1", "id": "q1", "type": "text"}), 0,
        {"q1": "Describe your experience with Python"})
    assert entry["label"] == "Describe your experience with Python"


# --------------------------------------------------- owner overrides (CA8.4)
def test_owner_overrides_replace_the_plan():
    fields = [
        {"id": "email", "label": "Email", "type": "email", "required": True},
        {"id": "q1", "label": "Describe your Python work", "type": "text", "required": True},
        {"id": "resume", "label": "Resume", "type": "file", "required": True},
    ]
    plan = career_browser.plan_fill(fields, {"email": "old@example.com"},
                                    {"cv": "/tmp/cv.md"})
    out = career_browser._apply_overrides(plan, fields, {
        "email": "new@example.com", "q1": "Typed answer", "resume": "/tmp/evil.pdf"})
    filled = {row["field_id"]: row["value"] for row in out["fill"]}
    assert filled["email"] == "new@example.com"
    assert filled["q1"] == "Typed answer"
    assert filled["resume"] == "/tmp/cv.md"          # a file override is ignored


def test_start_types_the_owner_overrides(job, ui):
    browser = FakeBrowser()
    asker = FakeAsker((True, "fill", None), (True, "leave", None))
    career_browser.start(job["id"], browser=browser, ask=asker,
                         notify=lambda n: None,
                         overrides={"phone": "+254799999999"})
    assert browser.fills()["phone"] == "+254799999999"
    career_browser.cancel(job["id"])
