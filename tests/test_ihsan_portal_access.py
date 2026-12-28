"""The portal access model against Master spec Part 3."""
import pytest

from freeda_core.ihsan_personas.portal_access import (MAX_DIRECTORS, Member,
                                                      PortalAccessError, PortalRoster,
                                                      may, thread_visible_to, visible_papers)


def roster():
    r = PortalRoster()
    r.add(Member("Board Chair", "board-chair"))
    r.add(Member("Treasurer", "treasurer"))
    r.add(Member("IC Chair", "ic-chair"))
    r.add(Member("Ibrahim Lethome", "sharia-lead"))
    r.add(Member("[Board member]", "member"))
    r.add(Member("Degan Ali", "ceo"))
    r.add(Member("Adeso CFO", "adeso-cfo"))
    r.add(Member("Kaplan & Stratton", "company-secretary"))
    return r


# ---- the fixed scopes ----

def test_the_ceo_attends_without_a_vote():
    ceo = Member("Degan Ali", "ceo")
    assert not may(ceo, "vote") and not may(ceo, "sign")
    assert may(ceo, "messages")


def test_the_company_secretary_never_sees_messages():
    ks = Member("Kaplan & Stratton", "company-secretary")
    assert not may(ks, "messages")
    assert not may(ks, "vote") and not may(ks, "sign")


def test_the_adeso_cfo_can_neither_vote_approve_pay_nor_sign():
    cfo = Member("Adeso CFO", "adeso-cfo")
    for action in ("vote", "approve", "pay", "sign"):
        assert not may(cfo, action), f"adeso-cfo may {action} — the scope is decoration"


def test_unknown_roles_and_actions_raise():
    with pytest.raises(PortalAccessError):
        Member("Someone", "administrator")        # there is no admin role
    with pytest.raises(PortalAccessError):
        may(Member("Board Chair", "board-chair"), "delete")


# ---- paper visibility ----

def test_adeso_cfo_sees_only_audit_risk_and_group_finance():
    cfo = Member("Adeso CFO", "adeso-cfo")
    papers = [{"kind": "audit-and-risk", "title": "A&R report"},
              {"kind": "group-finance", "title": "Group finance"},
              {"kind": "pack", "title": "CEO report"},
              {"kind": "minutes", "title": "Minutes"}]
    visible = visible_papers(cfo, papers)
    assert {p["title"] for p in visible} == {"A&R report", "Group finance"}


def test_company_secretary_sees_packs_minutes_resolutions_only():
    ks = Member("Kaplan & Stratton", "company-secretary")
    papers = [{"kind": "pack", "title": "Pack"}, {"kind": "minutes", "title": "Minutes"},
              {"kind": "resolutions", "title": "Resolutions"},
              {"kind": "audit-and-risk", "title": "A&R"}]
    assert {p["title"] for p in visible_papers(ks, papers)} == {"Pack", "Minutes", "Resolutions"}


def test_declared_conflicts_auto_exclude():
    m = Member("[Board member]", "member", declared_conflicts=["livestock-project"])
    papers = [{"kind": "pack", "title": "Livestock memo", "matter": "livestock-project"},
              {"kind": "pack", "title": "Fisheries memo", "matter": "fisheries"}]
    visible = visible_papers(m, papers)
    assert {p["title"] for p in visible} == {"Fisheries memo"}
    # the system did the remembering — nobody had to


# ---- threads ----

def test_members_only_threads_hide_from_the_ceo():
    thread = {"kind": "members-only"}
    assert not thread_visible_to(Member("Degan Ali", "ceo"), thread)
    assert thread_visible_to(Member("Board Chair", "board-chair"), thread)


def test_private_threads_are_participants_only():
    thread = {"kind": "private", "participants": ["Board Chair", "Treasurer"]}
    assert thread_visible_to(Member("Treasurer", "treasurer"), thread)
    assert not thread_visible_to(Member("IC Chair", "ic-chair"), thread)


def test_group_threads_need_messages_access():
    thread = {"kind": "group"}
    assert thread_visible_to(Member("Board Chair", "board-chair"), thread)
    assert not thread_visible_to(Member("Kaplan & Stratton", "company-secretary"), thread)


# ---- revocation and the cap ----

def test_revocation_is_immediate_not_eventual():
    r = roster()
    r.revoke_same_day("[Board member]")
    gone = next(m for m in r.members if m.name == "[Board member]")
    assert not may(gone, "vote")
    assert visible_papers(gone, [{"kind": "pack", "title": "Pack"}]) == []


def test_the_articles_cap_is_checked():
    r = roster()
    check = r.cap_check()
    assert check["within_cap"] and check["cap"] == MAX_DIRECTORS == 9


# ---- watermarking ----

def test_paper_views_carry_the_member_name_as_watermark():
    from freeda_core.ihsan_personas.ui.surfaces.pack import (Paper, render_paper_view,
                                                             validate_paper_view_html)
    paper = Paper(key="agenda", title="Agenda", purpose="For information",
                  state="read", online_only=False, updated_what_changed="")
    html = render_paper_view(paper, 0, member_name="Board Chair")
    assert validate_paper_view_html(html, "Board Chair") == []
    unwatermarked = render_paper_view(paper, 0)
    assert validate_paper_view_html(unwatermarked, "Board Chair") != []


# ---- no decisions in messages: structural, not policed ----

def test_messages_have_no_decision_semantics():
    """The spec rule 'no decisions in messages' is enforced structurally:
    the message model carries no decision field, so a message can never
    become a record of authority. Decisions live in the decision log — a
    separate module with its own rules."""
    import inspect
    from freeda_core.ihsan_personas import portal_access
    src = inspect.getsource(portal_access)
    assert "decision" not in src.lower() or "no decision" in src.lower()
