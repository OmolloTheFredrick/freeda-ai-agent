"""The plan's strict remainder: real primary actions, access-kernel wiring,
reader tools."""
import json
from datetime import date

import pytest

from freeda_core.ihsan_personas.ui.subpage_content import (
    load_payment_states, start_company, start_payment, _load_trackers,
)
from freeda_core.ihsan_personas.ui.server import perform_primary_action, build_demo_loop
from freeda_core.ihsan_personas.resolutions import demo_resolution
from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext
from freeda_core.ihsan_personas.ui.surfaces.portal_screens import render_signing
from freeda_core.ihsan_personas.portal_access import Member as AccessMember


# ---- primary actions change real state
def test_start_company_creates_a_real_tracker(tmp_path):
    _load_trackers(tmp_path)                       # seeds the two spec companies
    tracker = start_company(tmp_path, "[Third company]")
    again = _load_trackers(tmp_path)
    assert any(t.company == "[Third company]" for t in again)
    assert tracker.progress[0].state == "in-progress"


def test_duplicate_companies_are_refused(tmp_path):
    _load_trackers(tmp_path)
    with pytest.raises(ValueError, match="already being set up"):
        start_company(tmp_path, "[New company]")


def test_prepare_payment_lands_at_prepared(tmp_path):
    state = start_payment(tmp_path, "payment-001")
    assert state.stage == "prepared"               # the kernel's first stage
    assert load_payment_states(tmp_path)["payment-001"]["stage"] == "prepared"


def test_perform_primary_action_end_to_end(tmp_path):
    loop = build_demo_loop(tmp_path, date(2026, 12, 28))
    _load_trackers(loop.root)
    result = perform_primary_action(loop, "/p/governance/companies/new-companies")
    assert "created" in result
    result = perform_primary_action(loop, "/p/governance/group-finance-after-the-erp/payments-to-approve")
    assert result["at"] == "prepared"


def test_pages_without_a_backend_have_no_button():
    from freeda_core.ihsan_personas.ui.server import PRIMARY_ACTIONS
    # the button exists only where the click performs something real
    assert len(PRIMARY_ACTIONS) == 2


def test_payment_stepper_shows_real_pipeline_state(tmp_path):
    from freeda_core.ihsan_personas.ui.subpage_content import payments_content
    start_payment(tmp_path, "payment-001")
    html = payments_content(tmp_path)
    assert "payment-001" in html and 'data-state="in-progress"' in html


# ---- portal access kernel wiring
def test_signless_members_never_see_the_button():
    cfo = AccessMember(name="[Adeso CFO]", role="adeso-cfo")
    html = render_signing(MemberContext(name="x", groups=("board",)), demo_resolution(), access=cfo)
    assert "Sign electronically" not in html
    assert "does not sign" in html


def test_conflicted_members_are_excluded():
    member = AccessMember(name="[Board member]", role="member",
                          declared_conflicts=["wr-bank-account-new-company"])
    html = render_signing(MemberContext(name="x", groups=("board",)), demo_resolution(), access=member)
    assert "Sign electronically" not in html
    assert "excluded from this resolution" in html


def test_directors_sign_normally():
    member = AccessMember(name="[Board member]", role="member")
    html = render_signing(MemberContext(name="x", groups=("board",)), demo_resolution(), access=member)
    assert "Sign electronically" in html


def test_the_demo_roster_is_the_spec_eight():
    from freeda_core.ihsan_personas.ui.server import demo_roster
    roster = demo_roster()
    assert len(roster.members) == 8
    assert roster.cap_check()["within_cap"]


def test_documents_page_respects_scope():
    from freeda_core.ihsan_personas.portal_access import visible_papers
    cfo = AccessMember(name="[Adeso CFO]", role="adeso-cfo")
    papers = [{"title": "CEO report", "kind": "pack"},
              {"title": "Group finance report", "kind": "group-finance"},
              {"title": "Audit and risk report", "kind": "audit-and-risk"}]
    visible = visible_papers(cfo, papers)
    assert [p["title"] for p in visible] == ["Group finance report", "Audit and risk report"]


# ---- reader tools exist in the markup and the js
def test_reader_tools_are_live_not_dead():
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    html = render_portal_page("/portal/paper")
    assert "data-highlight-tool" in html and "data-show-changes" in html
    assert "ln-change" in html and "portal.js" in html
    js = open("core/freeda_core/ihsan_personas/ui/static/portal.js").read()
    assert "highlight-armed" in js and "ln-change" in js


# ---- the signing and approving posts are the kernels, not theatre
@pytest.fixture(autouse=False)
def fresh_portal():
    from freeda_core.ihsan_personas.ui.server import _PORTAL_RECORDS
    _PORTAL_RECORDS.clear()
    yield
    _PORTAL_RECORDS.clear()


def test_the_sign_button_sleeps_until_the_question_is_answered(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    html = render_portal_page("/portal/sign")
    assert "disabled" in html and "conflict question comes first" in html
    assert 'data-interest="no"' in html and 'data-interest="yes"' in html


def test_signing_without_answering_is_refused_by_the_kernel(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action
    result = perform_portal_action("/portal/api/sign", {})
    assert "conflict question" in result["refused"]


def test_the_full_signing_flow_changes_the_record(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action, render_portal_page
    perform_portal_action("/portal/api/interest", {"answer": "no"})
    result = perform_portal_action("/portal/api/sign", {})
    assert result["signed"] and result["status"]["signed"] == 4
    html = render_portal_page("/portal/sign")
    assert "your signature is recorded" in html and "Who has signed · 4 of 5" in html


def test_declaring_an_interest_excludes_without_a_button(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action, render_portal_page
    perform_portal_action("/portal/api/interest", {"answer": "yes"})
    html = render_portal_page("/portal/sign")
    assert "excluded from this resolution" in html and 'data-action="sign"' not in html


def test_double_signing_is_refused(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action
    perform_portal_action("/portal/api/interest", {"answer": "no"})
    perform_portal_action("/portal/api/sign", {})
    assert "already signed" in perform_portal_action("/portal/api/sign", {})["refused"]


def test_chair_actions_land_in_the_queue_kernel(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action, render_portal_page
    result = perform_portal_action("/portal/api/chair-action",
                                   {"action": "approve", "request": "trip-city2-feb"})
    assert result["recorded"] == "approve" and result["undo_seconds"] == 15
    html = render_portal_page("/portal/approve")
    assert "Nothing waiting" in html            # the queue honestly empties
    from freeda_core.ihsan_personas.ui.server import portal_records
    from datetime import date
    report = portal_records()["chair_queue"].ceo_report(date.today())
    assert any(line["action"] == "approve" for line in report)   # the CEO hears the same day


def test_a_non_action_is_refused_verbatim(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action
    result = perform_portal_action("/portal/api/chair-action", {"action": "shred", "request": "x"})
    assert "approve, edit or reject" in result["refused"]


def test_the_procurement_stepper_is_on_its_page(tmp_path):
    from freeda_core.ihsan_personas.ui.subpage_content import enrichments
    content = enrichments(tmp_path, date(2026, 12, 28))
    html = content["/p/governance/procurement/orders-contracts"]
    assert "Nothing is being procured" in html and "Order and contract" in html


# ---- the portal's last three tabs are real screens, not stubs
def test_no_portal_tab_is_a_stub():
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    for tab in ("/portal/messages", "/portal/members", "/portal/meetings"):
        assert "fixture theatre" not in render_portal_page(tab)


def test_messages_pass_through_the_access_kernel():
    from freeda_core.ihsan_personas.ui.surfaces.portal_screens import render_messages
    from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext
    threads = [
        {"kind": "group", "title": "Board", "last": "x", "when": "now"},
        {"kind": "members-only", "title": "Directors only", "last": "x", "when": "now"},
    ]
    member = AccessMember(name="[Board member]", role="member")
    html = render_messages(MemberContext(name="x", groups=("board",)), member, threads)
    assert "Directors only" in html                       # a director sees it
    ceo = AccessMember(name="Degan Ali", role="ceo")
    html = render_messages(MemberContext(name="x", groups=("board",)), ceo, threads)
    assert "Directors only" not in html                   # the CEO never does
    assert "not yours to see" in html                     # and the page says why


def test_private_threads_are_participants_only():
    from freeda_core.ihsan_personas.ui.surfaces.portal_screens import render_messages
    from freeda_core.ihsan_personas.ui.surfaces.portal import MemberContext
    threads = [{"kind": "private", "title": "Secret", "last": "x", "when": "now",
                "participants": ["Someone else"]}]
    member = AccessMember(name="[Board member]", role="member")
    html = render_messages(MemberContext(name="x", groups=("board",)), member, threads)
    assert "Secret" not in html


def test_members_page_is_the_roster_with_the_cap():
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    html = render_portal_page("/portal/members")
    assert "up to 9" in html and "This is you" in html
    assert "Kaplan &amp; Stratton" in html or "Kaplan & Stratton" in html   # the company secretary


def test_meetings_page_is_the_year_planner():
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    html = render_portal_page("/portal/meetings")
    assert "Year planner, 2027" in html and "Strategy day" in html
    assert "the next two quarters" in html.lower().replace("\n", " ") or "two quarters" in html


# ---- no dead buttons anywhere in the portal; comments save into the kernel
def test_no_dead_buttons_on_any_portal_page():
    import re
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    for path in ("/portal", "/portal/sign", "/portal/approve", "/portal/paper", "/portal/day",
                 "/portal/messages", "/portal/members", "/portal/meetings"):
        for match in re.finditer(r"<button[^>]*>([^<]+)</button>", render_portal_page(path)):
            assert "data-" in match.group(0) or "disabled" in match.group(0), \
                f"{path}: dead button {match.group(1)!r}"


def test_comments_save_with_the_kernels_rules(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action, portal_records
    result = perform_portal_action("/portal/api/comment",
                                   {"text": "check the cash assumption", "visibility": "only-me"})
    assert result["saved"] == "c-1" and "30 days" in result["deletion"]
    comment = portal_records()["comments"][0]
    assert not comment.visible_to("ceo")           # only-me is absolute, even to her
    result = perform_portal_action("/portal/api/comment", {"text": "", "visibility": "only-me"})
    assert "refused" in result


def test_shared_comments_keep_seven_years(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action, portal_records
    perform_portal_action("/portal/api/comment", {"text": "agreed", "visibility": "everyone"})
    comment = portal_records()["comments"][0]
    assert comment.visible_to("ceo") and comment.visible_to("ceo-agent")   # both, as written


# ---- declarations and link integrity
def test_the_declaration_flow_end_to_end(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action, render_portal_page
    assert "data-sign-declaration" in render_portal_page("/portal/declare")
    perform_portal_action("/portal/api/interest-add", {"detail": "[Hotel], shareholder",
                                                       "category": "Shareholdings"})
    result = perform_portal_action("/portal/api/declare-sign", {})
    assert result["signed"]
    html = render_portal_page("/portal/declare")
    assert "submitted, visible" in html and "data-sign-declaration" not in html


def test_a_signed_declaration_does_not_grow(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action
    perform_portal_action("/portal/api/declare-sign", {})
    result = perform_portal_action("/portal/api/interest-add", {"detail": "late addition"})
    assert "new declaration" in result["refused"]


def test_an_empty_interest_is_not_an_interest(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import perform_portal_action
    result = perform_portal_action("/portal/api/interest-add", {"detail": "  "})
    assert "refused" in result


def test_no_dead_links_on_any_portal_page():
    import re
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    valid = {"/portal", "/portal/sign", "/portal/approve", "/portal/paper", "/portal/day",
             "/portal/messages", "/portal/members", "/portal/meetings", "/portal/documents",
             "/portal/declare"}
    for path in sorted(valid):
        for match in re.finditer(r'href="([^"]*)"', render_portal_page(path)):
            href = match.group(1)
            if href.startswith("#"):
                assert href == "#changes", f"{path}: dead anchor {href}"
            elif href.startswith("/portal"):
                assert href in valid, f"{path}: link to nowhere {href}"


def test_for_you_rows_navigate_and_never_perform(fresh_portal):
    from freeda_core.ihsan_personas.ui.server import render_portal_page
    html = render_portal_page("/portal")
    assert 'href="/portal/sign"' in html and 'href="/portal/declare"' in html
    assert 'data-action="sign"' not in html   # a row must never post a signature


# ---- the audit's last two open items
def test_decisions_are_not_made_in_messages():
    from freeda_core.ihsan_personas.portal_access import message_may_carry
    result = message_may_carry("After discussion, it is resolved that we open the account.")
    assert not result["allowed"] and "resolutions" in result["reason"]
    assert message_may_carry("Could we speak before the 19th about item 5?")["allowed"]
    assert message_may_carry("Thank you, see you on the 19th.")["allowed"]


def test_signed_declarations_exclude_through_the_whole_chain():
    from datetime import date
    from freeda_core.ihsan_personas.declarations import Declaration, Interest, apply_declarations
    from freeda_core.ihsan_personas.portal_access import Member, PortalRoster, visible_papers
    roster = PortalRoster()
    roster.add(Member(name="[Board member]", role="member"))
    declaration = Declaration(member="[Board member]", year=2027)
    declaration.interests.append(Interest(category="Directorships", detail="[Company], director"))
    declaration.exclude_from("wr-bank-account-new-company")
    # unsigned: the draft carries no weight
    apply_declarations(roster, [declaration])
    assert roster.members[0].declared_conflicts == []
    # signed: the exclusion falls out of the record, automatically
    declaration.sign(date(2027, 1, 5))
    result = apply_declarations(roster, [declaration])
    assert result["applied"] == [{"member": "[Board member]",
                                  "excluded_from": "wr-bank-account-new-company"}]
    papers = [{"title": "Bank mandate", "kind": "pack", "matter": "wr-bank-account-new-company"},
              {"title": "CEO report", "kind": "pack"}]
    visible = visible_papers(roster.members[0], papers)
    assert [p["title"] for p in visible] == ["CEO report"]     # the system remembers


def test_the_audits_closed_items_stay_closed():
    # watch-list arithmetic and travel documents already live in thresholds.py —
    # this pins that the audit's B-items never regress
    from freeda_core.ihsan_personas.thresholds import watch_list_entry, travel_document_alerts
    hit = watch_list_entry([-0.16, -0.17], None)
    assert hit["on_watch_list"] and "15% below plan" in hit["reasons"][0]
    from datetime import date
    alerts = travel_document_alerts(date(2027, 3, 1), 2, date(2027, 1, 1))
    assert any("blank" in a["kind"] or "pages" in a["detail"] for a in alerts)


# ---- item A: the settings parameter table, whole and changeable
@pytest.fixture(autouse=False)
def fresh_settings():
    import freeda_core.ihsan_personas.ui.server as srv
    srv._SETTINGS_STORE = None
    yield
    srv._SETTINGS_STORE = None


def test_the_full_table_renders_not_a_miniature(fresh_settings, tmp_path):
    from freeda_core.ihsan_personas.ui.server import compose_settings, build_demo_loop
    loop = build_demo_loop(tmp_path, date(2026, 12, 28))
    html = compose_settings(loop, date(2026, 12, 28))
    assert html.count("data-key=") >= 45                     # all seven sections' worth
    for section in ("Your day", "Notifications and quiet hours", "Approvals and safety",
                    "Timings and reminders", "Board portal", "People and access", "The agent"):
        assert section in html


def test_the_ceos_own_settings_change_and_persist(fresh_settings):
    from freeda_core.ihsan_personas.ui.server import perform_settings_change, settings_store
    result = perform_settings_change({"setting": "daily-briefing", "value": "8:30 a.m."})
    assert result["changed"] == "daily-briefing"
    assert settings_store().settings["daily-briefing"].value == "8:30 a.m."


def test_important_settings_refuse_without_adeso_it(fresh_settings):
    from freeda_core.ihsan_personas.ui.server import perform_settings_change
    result = perform_settings_change({"setting": "signing-rules", "value": "anything"})
    assert "together" in result["refused"]                   # the refusal is the model working


def test_locked_settings_refuse_with_the_reason(fresh_settings):
    from freeda_core.ihsan_personas.ui.server import perform_settings_change
    result = perform_settings_change({"setting": "ask-me-first", "value": False})
    assert "locked" in result["refused"].lower()
    assert "authorisation matrix" in result["refused"]


def test_changes_land_in_the_session_log(fresh_settings, tmp_path):
    from freeda_core.ihsan_personas.ui.server import (
        perform_settings_change, compose_settings, build_demo_loop)
    perform_settings_change({"setting": "daily-briefing", "value": "8:30 a.m."})
    loop = build_demo_loop(tmp_path, date(2026, 12, 28))
    html = compose_settings(loop, date(2026, 12, 28))
    assert "Activity log" in html and "8:30 a.m." in html    # before and after, as required


def test_elsewhere_links_are_real_routes(fresh_settings, tmp_path):
    from freeda_core.ihsan_personas.ui.server import compose_settings, build_demo_loop
    loop = build_demo_loop(tmp_path, date(2026, 12, 28))
    html = compose_settings(loop, date(2026, 12, 28))
    assert 'href="/calendar"' in html and 'href="/portal/members"' in html
    assert 'data-open' not in html                           # no dead data-open indirection


# ---- responsiveness is structural, not cosmetic
def test_the_nav_toggle_is_present_and_css_only(tmp_path):
    from freeda_core.ihsan_personas.ui.server import build_demo_loop, compose_home
    from freeda_core.ihsan_personas.ui.surfaces.chrome import chromify
    loop = build_demo_loop(tmp_path, date(2026, 12, 28))
    html = chromify(compose_home(loop, date(2026, 12, 28)), "/")
    assert 'id="nav-toggle"' in html and 'for="nav-toggle"' in html
    css = open("core/freeda_core/ihsan_personas/ui/static/ihsan.css").read()
    assert ".nav-toggle-cb:checked" in css              # the open state is pure css
    assert css.count("@media") >= 3                     # real breakpoints exist


def test_tables_scroll_instead_of_crushing():
    css = open("core/freeda_core/ihsan_personas/ui/static/ihsan.css").read()
    assert "overflow-x" in css and "min-width" in css
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        from freeda_core.ihsan_personas.ui.server import build_demo_loop, compose_pipeline
        loop = build_demo_loop(Path(td), date(2026, 12, 24))
        assert 'class="tw"' in compose_pipeline(loop, date(2026, 12, 24))


def test_the_portal_has_narrow_rules_too():
    css = open("core/freeda_core/ihsan_personas/ui/static/portal.css").read()
    assert "@media(max-width:520px)" in css and ".tw" in css


# ---- icons, never emojis
def test_type_chips_are_svg_icons_never_glyphs(tmp_path):
    from freeda_core.ihsan_personas.ui.server import build_demo_loop, compose_home
    loop = build_demo_loop(tmp_path, date(2026, 12, 28))
    html = compose_home(loop, date(2026, 12, 28))
    assert '<svg class="icon"' in html
    for entity in ("&#9888;", "&#9201;", "&#9993;", "&#9670;", "&#127908;"):
        assert entity not in html


def test_no_emoji_presenting_glyph_survives_on_any_page(tmp_path):
    import re
    import freeda_core.ihsan_personas.ui.server as srv
    pat = re.compile('[⏰-⏿⚠✉⬆🎙◆⏱⌛⏳✅❌⭐▸☰↗◐○]')
    loop = srv.build_demo_loop(tmp_path, date(2026, 12, 28))
    pages = [srv.compose_home(loop, date(2026, 12, 28)), srv.compose_pipeline(loop, date(2026, 12, 28)),
             srv.compose_settings(loop, date(2026, 12, 28)), srv.render_portal_page("/portal/sign"),
             srv.render_portal_page("/portal/approve")]
    from freeda_core.ihsan_personas.ui.surfaces.mobile_workspace import render_mobile_home
    pages.append(render_mobile_home(loop.tick(date(2026, 12, 28))))
    for html in pages:
        assert not pat.findall(html), pat.findall(html)


def test_the_icon_set_is_closed_and_styled_like_the_mockups():
    from freeda_core.ihsan_personas.ui.surfaces.icons import icon, ICON_NAMES
    for name in ("alert", "approval", "decision", "deadline", "message"):
        svg = icon(name)
        assert 'viewBox="0 0 24 24"' in svg and 'stroke="currentColor"' in svg  # the feather style
        assert "aria-hidden" in svg                       # the words carry the meaning
    import pytest as _pytest
    with _pytest.raises(KeyError):
        icon("whatever")                                  # additions come through the set, never glyphs
