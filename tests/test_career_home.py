"""CA6 Home career widgets: fragments, placeholder wiring and owner actions.

Everything runs under a throwaway ``FREEDA_HOME`` (the ``freeda_home`` fixture),
so the real ``~/.freeda`` is never read or written.
"""
from __future__ import annotations

import json

import pytest

from freeda_core import career
from freeda_core.career import briefing, store
from freeda_app.surfaces import workspace


def _job(url: str, title: str = "Staff ML Engineer", company: str = "Northwind",
         score: int = 90, state: str = "shortlisted") -> str:
    row = store.upsert({"url": url, "title": title, "company": company,
                        "location": "Remote"})
    store.set_score(row["id"], score, ["reason one", "reason two"])
    if state != "new":
        store.set_state(row["id"], state)
    return row["id"]


def test_flag_off_shows_off_state_and_touches_nothing(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    out = workspace._career_html()
    assert "Career agent off" in out["status_span"]
    assert "No shortlisted roles yet" in out["rows"]
    assert out["badge"] == "0 shortlisted"
    assert not career.root().exists()


def test_flag_on_fragments_come_from_the_store(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/1", score=92)
    briefing.write("today", {
        "setup": False,
        "counts": {"seen": 3, "new": 4, "known": 1, "scored": 1, "cap": 40},
        "note": "",
        "jobs": [{"id": jid, "title": "Staff ML Engineer", "company": "Northwind",
                  "score": 92, "reasons": ["reason one"]}],
    })
    out = workspace._career_html()
    assert out["score"] == "92"
    assert out["arc"] == "202 220"
    assert "4 new matches" in out["count"]
    assert out["badge"] == "1 shortlisted"
    assert "Staff ML Engineer" in out["role"] and "Northwind" in out["role"]
    assert "Staff ML Engineer" in out["rows"]
    # a shortlisted job offers a dismiss action, not another shortlist
    assert 'data-career-action="dismiss"' in out["rows"]
    assert 'data-career-action="shortlist"' not in out["rows"]


def test_home_html_fills_career_placeholders(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    page = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_CAREER_" not in page
    assert 'id="career-pipeline-card"' in page
    assert 'id="careerStatusText"' in page


def test_home_html_off_state_when_flag_off(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    page = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_CAREER_" not in page
    assert "Career agent off" in page
    assert not career.root().exists()


def test_shortlist_and_dismiss_change_the_store(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/2", state="new")
    api = workspace.WorkspaceApi()
    assert api.career_shortlist(jid)["ok"] is True
    assert store.get(jid)["state"] == "shortlisted"
    assert api.career_dismiss(jid)["ok"] is True
    assert store.get(jid)["state"] == "dismissed"


def test_actions_refuse_when_flag_off(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    api = workspace.WorkspaceApi()
    res = api.career_shortlist("whatever")
    assert res["ok"] is False and "FREEDA_CAREER" in res["error"]


def test_each_shortlisted_role_gets_a_card_with_about_this_role(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    _job("https://jobs.example.com/a", title="Staff ML Engineer", score=92,
         state="shortlisted")
    _job("https://jobs.example.com/b", title="Senior Web Engineer", score=75,
         state="tailored")
    _job("https://jobs.example.com/c", title="Not Shortlisted", score=70, state="new")
    out = workspace._career_html()
    cards = out["cards"]
    assert "Staff ML Engineer" in cards and "Senior Web Engineer" in cards
    assert "Not Shortlisted" not in cards               # only shortlisted+ roles
    assert cards.count("+ About This Role") == 2
    assert cards.count("career-about-btn") == 2
    assert cards.count("data-career-role=") == 2
    assert out["active_badge"] == "2 shortlisted"


def test_shortlisting_a_role_adds_its_card(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/d", title="Backend Engineer", state="new")
    assert "Backend Engineer" not in workspace._career_html()["cards"]
    api = workspace.WorkspaceApi()
    assert api.career_shortlist(jid)["ok"] is True
    assert "Backend Engineer" in workspace._career_html()["cards"]


def test_home_html_fills_the_career_cards_placeholders(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    _job("https://jobs.example.com/e", title="Platform Engineer", state="shortlisted")
    page = workspace.WorkspaceApi().home_html()
    assert 'id="career-briefing-card"' in page
    assert 'id="careerShortlisted"' in page          # cards live in the briefing widget
    assert 'id="career-shortlisted-card"' not in page  # no separate widget
    assert 'id="careerRoleModal"' in page            # the About modal shell
    assert 'id="careerRoleBody"' in page
    assert "Platform Engineer" in page
    assert "+ About This Role" in page
    assert "data-career-role=" in page
    assert '<details class="career-about"' not in page   # inline expander replaced by the modal
    assert "<!--FREEDA_CAREER_" not in page
    # prove the card sits between the briefing and the pipeline widgets
    assert (page.index('id="career-briefing-card"')
            < page.index('id="careerShortlisted"')
            < page.index('id="career-pipeline-card"'))


def test_flag_off_has_no_shortlisted_cards(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    out = workspace._career_html()
    assert out["active_badge"] == "0 shortlisted"
    assert "+ About This Role" not in out["cards"]


# ------------------------------------------------------- role detail (About tab)
def test_role_detail_is_deterministic_and_owner_only(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/r", title="Staff ML Engineer",
               company="Northwind", score=92)
    out = workspace.WorkspaceApi().career_role_detail(jid)
    assert out["ok"] is True
    assert out["title"] == "Staff ML Engineer" and out["company"] == "Northwind"
    assert out["score"] == 92 and out["state"] == "shortlisted"
    assert out["url"] == "https://jobs.example.com/r"
    assert out["reasons"] == ["reason one", "reason two"]
    assert out["gaps"] == [] and out["cons"] == []        # generated later
    assert out["tailored"] is False
    assert out["files"] == []


def test_role_detail_reports_tailored_files_and_check(freeda_home, monkeypatch):
    from freeda_core.career import tailor

    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/t", title="Senior Web Engineer", score=75)
    tailor.save(store.get(jid), {"cv_md": "CV body", "cover_md": "Cover body",
                                 "check": {"ok": True, "flagged": []}})
    store.set_state(jid, "tailored")
    out = workspace.WorkspaceApi().career_role_detail(jid)
    assert out["tailored"] is True
    assert out["check"]["ok"] is True
    names = {f["name"] for f in out["files"]}
    assert {"cv.md", "cover.md", "job.json"} <= names


def test_role_detail_refuses_flag_off_and_unknown(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    api = workspace.WorkspaceApi()
    assert api.career_role_detail("whatever")["ok"] is False
    monkeypatch.setenv("FREEDA_CAREER", "1")
    assert api.career_role_detail("missing")["ok"] is False


def test_home_host_routes_the_role_detail_request(freeda_home):
    from pathlib import Path

    from freeda_app.paths import assets_dir

    js = ((assets_dir() / "workspace_improvements.html")
          .read_text(encoding="utf-8"))
    assert "msg.action === 'detail'" in js
    assert "career_role_detail" in js
    assert "career_detail" in js
    # A read-only detail must return before the Home re-render (HomeSync.sync), so
    # the merge does not tear down the open role modal (0179 bug, 0180).
    for action in ("detail", "generate", "save_draft", "apply"):
        assert "msg.action === '%s'" % action in js
        start = js.index("msg.action === '%s'" % action)
        sync = js.index("HomeSync.sync()", start)
        assert "return;" in js[start:sync]
    assert "career_generate_insights" in js
    assert "career_save_drafts" in js and "career_apply_start" in js
    assert "msg.action === 'preview_form'" in js and "career_preview_form" in js
    pv = js.index("msg.action === 'preview_form'")
    pv_sync = js.index("HomeSync.sync()", pv)
    assert "return;" in js[pv:pv_sync]


# ------------------------------------------------------- generated insights (CA8.2)
def test_role_detail_includes_cached_insights(freeda_home, monkeypatch):
    from freeda_core.career import insights

    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/i", title="Staff ML Engineer", score=90)
    insights.write(jid, {"valid": True, "salary": {"range": "KES 1", "basis": "estimate"},
                         "day_in_life": "x", "gaps": [], "learn": [], "pros": [], "cons": []})
    out = workspace.WorkspaceApi().career_role_detail(jid)
    assert out["insights"]["salary"]["range"] == "KES 1"
    assert out["insights_error"] == ""


def test_generate_insights_caches_and_returns_the_detail(freeda_home, monkeypatch):
    from freeda_core.career import insights

    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/g", title="Senior Web Engineer", score=75)
    payload = {"valid": True, "salary": {"range": "KES 200k", "basis": "estimate"},
               "day_in_life": "A day.", "gaps": ["TypeScript"], "learn": ["TS"],
               "pros": ["Drupal"], "cons": [], "generated_at": 1, "source_hash": "abc"}
    calls = []
    monkeypatch.setattr(insights, "generate", lambda job, cv: calls.append(job["id"]) or payload)
    out = workspace.WorkspaceApi().career_generate_insights(jid)
    assert calls == [jid]
    assert out["ok"] is True and out["insights"]["salary"]["range"] == "KES 200k"
    assert (career.root() / "applications" / jid / "insights.json").is_file()
    assert insights.read(jid)["gaps"] == ["TypeScript"]


def test_generate_insights_reports_a_failed_reply(freeda_home, monkeypatch):
    from freeda_core.career import insights

    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/f", title="Engineer", score=70)
    monkeypatch.setattr(insights, "generate",
                        lambda job, cv: {"valid": False, "error": "boom"})
    out = workspace.WorkspaceApi().career_generate_insights(jid)
    assert out["ok"] is True and out["insights_error"] == "boom"
    assert not (career.root() / "applications" / jid / "insights.json").exists()


def test_generate_insights_refuses_flag_off(freeda_home, monkeypatch):
    monkeypatch.delenv("FREEDA_CAREER", raising=False)
    assert workspace.WorkspaceApi().career_generate_insights("whatever")["ok"] is False


# ------------------------------------------------------- editing drafts (CA8.3)
def _tailored(jid, cv="Acme — Senior Backend Engineer\nSkills: Python"):
    from freeda_core.career import profile as prof, tailor

    prof.write_cv("Fred Omollo\nAcme — Senior Backend Engineer\n"
                  "Skills: Python, Postgres\nB.Sc Computer Science (2015)")
    tailor.save(store.get(jid), {"cv_md": cv, "cover_md": "Dear Acme,\nSincerely, Fred",
                                 "check": {"ok": True, "flagged": []}})
    store.set_state(jid, "tailored")


def test_role_detail_carries_the_drafts(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/dr", title="Senior Web Engineer", score=75)
    _tailored(jid)
    out = workspace.WorkspaceApi().career_role_detail(jid)
    assert out["drafts"]["cv.md"].startswith("Acme")
    assert out["drafts"]["cover.md"].startswith("Dear Acme")


def test_role_detail_reads_the_cached_form_json(freeda_home, monkeypatch):
    from freeda_core.career import tailor

    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/form", title="Senior Web Engineer", score=75)
    _tailored(jid)
    form = {"job_id": jid, "fields": [{"id": "first_name", "label": "First Name"}]}
    (tailor.application_dir(jid) / "form.json").write_text(json.dumps(form), encoding="utf-8")
    out = workspace.WorkspaceApi().career_role_detail(jid)
    assert out["form"] == form


def test_save_drafts_edits_job_local_and_keeps_tailored(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/sv", title="Senior Web Engineer", score=75)
    _tailored(jid)
    api = workspace.WorkspaceApi()
    out = api.career_save_drafts(jid, cv="Acme — Senior Backend Engineer\nSkills: Python",
                                 cover="Dear Acme,\nSincerely, Fred")
    assert out["ok"] and out["tailored"] is True
    assert out["drafts"]["cv.md"].startswith("Acme")


def test_save_drafts_flags_bad_edits_and_refuses_apply(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/sb", title="Senior Web Engineer", score=75)
    _tailored(jid)
    api = workspace.WorkspaceApi()
    out = api.career_save_drafts(jid, cv="Globex — Staff Engineer (2011)", cover="")
    assert out["ok"] and out["tailored"] is False
    assert out["check"]["flagged"]
    assert store.get(jid)["state"] == "shortlisted"


def test_apply_start_gates_and_starts_a_thread(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/ap", title="Senior Web Engineer", score=75)
    api = workspace.WorkspaceApi()
    assert api.career_apply_start(jid)["ok"] is False           # not tailored
    monkeypatch.setenv("FREEDA_CAREER_APPLY", "1")
    assert api.career_apply_start(jid)["ok"] is False           # still not tailored
    _tailored(jid)
    started: list[dict] = []
    monkeypatch.setattr("freeda_app.integrations.career_browser.start",
                        lambda job_id, **kwargs: started.append({"job": job_id, **kwargs}))
    out = api.career_apply_start(jid, overrides={"phone": "+254711111111"})
    assert out["ok"] is True and out["status"] == "started"
    workspace.WorkspaceApi._APPLY_THREADS[jid].join(timeout=2)
    assert started and started[0]["job"] == jid
    assert started[0]["overrides"] == {"phone": "+254711111111"}


def test_apply_start_accepts_a_json_override_string(freeda_home, monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")
    monkeypatch.setenv("FREEDA_CAREER_APPLY", "1")
    jid = _job("https://jobs.example.com/apjson", title="Senior Web Engineer", score=75)
    _tailored(jid)
    started: list[dict] = []
    monkeypatch.setattr("freeda_app.integrations.career_browser.start",
                        lambda job_id, **kwargs: started.append({"job": job_id, **kwargs}))
    api = workspace.WorkspaceApi()
    out = api.career_apply_start(jid, overrides='{"phone": "+254711111111"}')
    assert out["ok"] is True and out["status"] == "started"
    workspace.WorkspaceApi._APPLY_THREADS[jid].join(timeout=2)
    assert started and started[0]["overrides"] == {"phone": "+254711111111"}


def test_preview_form_returns_the_detail(freeda_home, monkeypatch):
    from freeda_app.integrations import career_browser

    monkeypatch.setenv("FREEDA_CAREER", "1")
    jid = _job("https://jobs.example.com/pf", title="Senior Web Engineer", score=75)
    fake = {"ok": True, "job_id": jid, "url": "https://jobs.example.com/pf",
            "fields": [{"id": "first_name", "label": "First Name", "type": "text",
                        "required": True}],
            "plan": {"fill": [], "check": [], "blank": [], "skip": []},
            "generated_at": 1}
    monkeypatch.setattr(career_browser, "preview",
                        lambda job_id, refresh=False: fake)
    out = workspace.WorkspaceApi().career_preview_form(jid)
    assert out["ok"] is True and out["form"] == fake