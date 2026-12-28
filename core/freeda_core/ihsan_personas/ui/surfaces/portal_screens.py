"""The portal's working screens — signing, approving, reading, meeting day.

Every screen is fed by its kernel: the resolution screen renders whatever
the resolution record holds, the approval card whatever the chair queue
checked. The mockup's words are the spec's words; the data is ours.
"""
from __future__ import annotations

from html import escape

from ...portal_access import Member as AccessMember, may, thread_visible_to
from ...resolutions import WrittenResolution
from ...chair_queue import ChairQueueItem
from .icons import icon
from .portal import COMMENT_DEFAULT, COMMENT_VISIBILITY, MemberContext, portal_chrome


def _pill(text: str, kind: str = "") -> str:
    cls = f"p {kind}".strip()
    return f'<span class="{cls}">{escape(text)}</span>'


def render_signing(member: MemberContext, resolution: WrittenResolution,
                   access: AccessMember | None = None) -> str:
    """The written-resolution screen: the full text, the attachments, the
    conflict question before the Sign button exists, and the live signatory
    checklist — who has signed, rendered from the record, never hard-coded.
    The access kernel decides whether the Sign button exists at all: a member
    without signing rights never sees one, and a member conflicted on the
    matter is excluded before any of it."""
    status = resolution.status()
    may_sign = may(access, "sign") if access is not None else True
    conflicted = (access is not None and resolution.resolution_id in access.declared_conflicts)
    viewer = next((sg for sg in resolution.signatories if sg.name == "You"), None)
    attachments = " · ".join(
        f'{escape(label)} ({pages} page{"s" if pages != 1 else ""})'
        for label, pages in resolution.attachments)
    signatory_rows = []
    for signer in resolution.signatories:
        state = _pill("Signed", "ok") if signer.signed else _pill("Not yet")
        signatory_rows.append(
            f'<div class="row"><div class="x"><b>{escape(signer.name)}</b></div>{state}</div>')
    resolution_card = (
        '<div class="card"><h2>The resolution</h2>'
        f'<p>{escape(resolution.text)}</p>'
        f'<p>{attachments}</p>'
        '<div class="conflict-check">Before you sign: do you have an interest in this matter? '
        '<button class="b sm" data-interest="no">No</button> '
        '<button class="b sm" data-interest="yes">Yes, declare it</button></div>'
        + signing_controls(viewer, may_sign, conflicted)
        + '<a class="b" href="/portal/paper">Add a comment on the paper</a>'
        '<p class="note">Signing opens the electronic signature service. Your signature is recorded '
        'with the date and time; you get a copy by email.</p></div>')
    checklist_card = (
        f'<div class="card"><h2>Who has signed · {status["signed"]} of {status["of"]}</h2>'
        + "".join(signatory_rows)
        + '<p class="note">Reminders go after 2 working days. A vote between meetings looks the '
          'same, with Approve, Reject or Abstain and a comment instead of Sign.</p></div>')
    content = (
        f'<span class="mu">For you · Sign · due {escape(resolution.due)}</span>'
        f'<h1>{escape(resolution.title)}</h1>'
        '<p class="mu">The directors resolve without a meeting. It passes when all '
        f'{status["of"]} directors have signed.</p>'
        f'<div class="two">{resolution_card}{checklist_card}</div>')
    return portal_chrome(member, content, current_tab="Home")


def signing_controls(viewer, may_sign: bool, conflicted: bool) -> str:
    """What the signing area shows depends on the record, in this order:
    excluded for a declared conflict; a role that does not sign; already
    signed; the question unanswered so the button stays asleep; awake."""
    if conflicted or (viewer is not None and viewer.conflict_declared):
        return ('<p class="note">You are excluded from this resolution — your declared conflict '
                'is on record.</p>')
    if not may_sign:
        return '<p class="note">Your role does not sign resolutions — you can read and comment.</p>'
    if viewer is not None and viewer.signed:
        return '<p><span class="p ok">Signed</span> your signature is recorded with the date and time.</p>'
    if viewer is not None and not viewer.interest_answered:
        return ('<button class="b dk" disabled>Sign electronically</button> '
                '<span class="note">the conflict question comes first</span> ')
    return '<button class="b dk" data-action="sign">Sign electronically</button> '


def render_chair_approval(member: MemberContext, item: ChairQueueItem) -> str:
    """The chair approval card: the request on the left, the verification
    ticks on the right — checked before it came to you."""
    r = item.request
    fields = [("Purpose", r.purpose), ("Dates", r.dates), ("Paid by", r.paid_by),
              ("Estimate", r.estimate), ("Cash advance", r.cash_advance)]
    rows = "".join(
        f'<div class="row"><div class="x"><b>{escape(label)}</b><small>{escape(value)}</small></div></div>'
        for label, value in fields)
    links = " · ".join(escape(a) for a in r.attachments)
    request_card = (
        '<div class="card"><h2>The request</h2>' + rows + f'<p>{links}</p>'
        f'<button class="b dk" data-chair-action="approve" data-request="{escape(item.request.request_id)}">Approve</button> '
        f'<button class="b" data-chair-action="edit" data-request="{escape(item.request.request_id)}">Edit</button> '
        f'<button class="b" data-chair-action="reject" data-request="{escape(item.request.request_id)}">Reject</button>'
        '<p class="note">You have 15 seconds to undo. Your approval is recorded with what you saw '
        'and when; that record is your sign-off. It is reported to the CEO the same day.</p></div>')
    ticks = "".join(f'<p><span class="tick">{icon("check", 13)}</span>{escape(check)}</p>' for check in item.checks)
    checks_card = (
        '<div class="card"><h2>Checked before it came to you</h2>' + ticks
        + '<p class="note">You see only the documents attached to this request, nothing else '
          'from the CEO&#8217;s workspace.</p></div>')
    content = (
        '<span class="mu">For you · Approve</span>'
        f'<h1>CEO trip request: {escape(r.destination)}</h1>'
        '<p class="mu">The CEO never approves her own trips. You approve them, until the finance '
        'policy says otherwise.</p>'
        f'<div class="two">{request_card}{checks_card}</div>')
    return portal_chrome(member, content, current_tab="Home")


def render_paper(member: MemberContext, paper: dict) -> str:
    """The paper reader: previous/next, the updated line with Show changes,
    the watermarked canvas, and the single comment box with the three-tier
    visibility — Only me the default, always."""
    title = escape(str(paper.get("title", "")))
    line_count = 22
    lines = "".join(
        f'<div class="ln{" ln-change" if i == 11 else ""}" style="width:{60 + (i * 17) % 38}%"></div>'
        for i in range(line_count))
    watermark = escape(member.name)
    values = {"Only me": "only-me", "People I choose": "people-i-choose",
              "Everyone who can see this paper": "everyone"}
    radios = []
    for choice in COMMENT_VISIBILITY:
        checked = " checked" if choice == COMMENT_DEFAULT else ""
        hint = {"Only me": "A private note. Deleted 30 days after the meeting.",
                "People I choose": "Members you pick. If you include the CEO, her AI assistant "
                                   "also reads it. Kept 7 years.",
                "Everyone who can see this paper": "Including the CEO and her AI assistant. "
                                                   "Kept 7 years."}[choice]
        radios.append(f'<label class="row"><input type="radio" name="w" value="{values[choice]}"{checked}>'
                      f'<div class="x"><b>{escape(choice)}</b><small>{escape(hint)}</small></div></label>')
    updated = ""
    if paper.get("updated"):
        updated = (f'<div class="note"><b>Updated {escape(str(paper["updated"]))}.</b> '
                   f'{escape(str(paper.get("update_summary", "")))} '
                   '<a href="#changes" data-show-changes>Show changes</a></div>')
    doc_card = (
        '<div class="card"><span class="mu">The demo holds this one paper — previous and next '
        'arrive with the rest of the pack.</span><br><br>'
        '<button class="b" data-highlight-tool>Highlight</button> '
        f'<span class="mu">Saved to read without internet · Page {escape(str(paper.get("page", "4 of 10")))}</span>'
        f'<h2 style="margin-top:20px">{escape(str(paper.get("section", "")))}</h2>'
        + lines +
        f'<p class="mu" style="text-align:center">{watermark} · Confidential</p></div>')
    comments_card = (
        '<div class="card"><h2>Comments and notes</h2>'
        '<textarea rows="2" style="width:100%" placeholder="Write a comment or a note" '
        'data-comment-text></textarea>'
        '<p class="mu">Who sees this</p>' + "".join(radios)
        + '<button class="b dk" data-save-comment>Save</button>'
        '<p class="note" data-comment-outcome hidden></p></div>')
    content = (
        f'<span class="mu">{escape(str(paper.get("crumb", "")))}</span>'
        f'<h1>{title}</h1>'
        f'<p class="mu">{escape(str(paper.get("subtitle", "")))}</p>'
        + updated + f'<div class="two">{doc_card}{comments_card}</div>')
    return portal_chrome(member, content, current_tab="Documents")


def render_meeting_day(member: MemberContext, meeting: dict) -> str:
    """Meeting-day home: the hero with Join on Teams, the agenda linked to
    papers with private-note counts, and the in-person logistics card."""
    agenda_rows = []
    for entry in meeting.get("agenda", []):
        time_, item = entry[0], entry[1]
        paper_link = entry[2] if len(entry) > 2 else ""
        notes = entry[3] if len(entry) > 3 else ""
        link_html = f'<a href="/portal/paper">{escape(paper_link)} &#8594;</a>' if paper_link else ""
        notes_html = f'<small>Your notes: {escape(str(notes))}</small>' if notes else ""
        agenda_rows.append(
            f'<div class="row"><small>{escape(time_)}</small><div class="x"><b>{escape(item)}</b>'
            f'{link_html}</div>{notes_html}</div>')
    logistics = "".join(
        f'<div class="row"><div class="x"><b>{escape(k)}</b><small>{escape(v)}</small></div></div>'
        for k, v in meeting.get("logistics", []))
    hero = (
        '<div class="hero"><div>Today · ' + escape(str(meeting.get("date", "")))
        + f'<h1>{escape(str(meeting.get("title", "Board meeting")))}</h1>'
        + escape(str(meeting.get("where", "")))
        + '</div><button class="b" data-action="join-teams">Join on Teams</button></div>')
    agenda_card = ('<div class="card"><h2>Agenda and papers</h2>'
                   '<p class="note">Press a paper to open it with your notes.</p>'
                   + "".join(agenda_rows) + "</div>")
    rail = ('<div class="g"><div class="card"><h2>If you are attending in person</h2>'
            + logistics + "</div>"
            '<div class="card"><h2>Recording</h2><p class="mu">The meeting is recorded for the '
            'minutes, with everyone&#8217;s consent. Draft minutes come to you within 14 days '
            'for your comments.</p></div></div>')
    content = hero + f'<div class="two">{agenda_card}{rail}</div>'
    return portal_chrome(member, content, current_tab="Meetings")


def render_messages(member: MemberContext, access: AccessMember, threads: list) -> str:
    """Messages: private ones to you first, then group threads, then comments
    on papers — and the access kernel filters before anything renders. A
    members-only thread is invisible to the CEO; the page never decides."""
    visible = [t for t in threads if thread_visible_to(access, t)]
    rows = []
    for thread in visible:
        kind_label = {"private": "Private · to you", "group": "Group discussion",
                      "members-only": "Members only — the CEO cannot see this thread",
                      "paper-comment": "Comment on a paper · everyone can see it"}.get(
                          thread.get("kind", "group"), "Group discussion")
        rows.append(
            f'<div class="row"><div class="x"><b>{escape(str(thread["title"]))}</b>'
            f'<small>{escape(kind_label)}<br>{escape(str(thread.get("last", "")))}</small></div>'
            f'<span class="mu">{escape(str(thread.get("when", "")))}</span></div>')
    hidden = len(threads) - len(visible)
    note = (f'<p class="note">{hidden} thread{"s" if hidden != 1 else ""} are not yours to see — '
            'the roster and the thread kind decide, not this page.</p>' if hidden else "")
    content = (f'<h1>Messages</h1><p class="mu">Messages to you come first.</p>'
               f'<div class="card">{"".join(rows)}</div>{note}')
    return portal_chrome(member, content, current_tab="Messages")


def render_members(member: MemberContext, roster, viewer_name: str) -> str:
    """Members: who is on the board and its committees, from the roster the
    kernel holds — the cap line is the articles' rule, the count is real."""
    rows = []
    for person in roster.members:
        you = '<small>This is you</small>' if person.name == viewer_name else ""
        rows.append(
            f'<div class="row"><div class="x"><b>{escape(person.name)}</b>'
            f'<small>{escape(person.role)} · '
            + ("signs resolutions" if may(person, "sign") else "attends without a vote")
            + '</small></div>' + you + '</div>')
    counts = roster.cap_check()
    content = (f'<h1>Members</h1><p class="mu">Who is on the board and its two committees. '
               'Names in brackets are placeholders until the board names its members. '
               f'More directors can be added, up to {counts["cap"]} (the articles will confirm '
               'the maximum).</p>'
               f'<div class="card"><h2>The roster · {len(roster.members)}</h2>{"".join(rows)}</div>')
    return portal_chrome(member, content, current_tab="Members")


# the year planner, verbatim from the mockup: Q1 fixed, Q2 to Q4 proposed and
# waiting for the board chair — the board_logistics kernel owns the lead times
YEAR_PLANNER_2027 = [
    ("January 19", "Board meeting, Q1", "In person and Teams", "fixed"),
    ("[Date]", "Strategy day", "In person", "fixed"),
    ("[Date]", "Audit and risk committee", "Online", "proposed"),
    ("[Date]", "Board meeting, Q2", "Online", "proposed"),
    ("[Date]", "Board meeting, Q3", "In person and Teams", "proposed"),
    ("[Date]", "Board meeting, Q4", "Online", "proposed"),
]


def render_meetings(member: MemberContext) -> str:
    """Meetings: every meeting this year with its status, and the rule the
    kernel enforces — agreed a year ahead, the next two quarters always fixed."""
    rows = "".join(
        f'<tr><td>{escape(date)}</td><td><b>{escape(what)}</b></td><td>{escape(how)}</td>'
        f'<td><span class="p{" ok" if status == "fixed" else ""}">{escape(status)}</span></td></tr>'
        for date, what, how, status in YEAR_PLANNER_2027)
    table = ('<div class="tw"><table><tr><th>Date</th><th>Meeting</th><th>How</th>'
             f'<th>Status</th></tr>{rows}</table></div>')
    content = ('<h1>Meetings</h1><p class="mu">Every meeting this year, and every past meeting '
               'with its pack, minutes and decisions.</p>'
               '<div class="card"><h2>Year planner, 2027</h2>'
               '<p class="note">Agreed with the board chair a year ahead. The next two quarters '
               'are always fixed. Q2 to Q4 dates are proposed and waiting for the board chair.</p>'
               + table + '</div>'
               '<div class="card"><h2>January 19 · Board meeting, Q1</h2>'
               '<p><a href="/portal/day">The meeting day</a> — venue, pick-up, prayer space, '
               'agenda and logistics.</p></div>')
    return portal_chrome(member, content, current_tab="Meetings")


def render_declare(member: MemberContext, declaration) -> str:
    """The annual declaration: the four categories, what the member has
    declared, Sign and submit — and the automatic-exclusion rule stated
    where the member signs, because it is the point of the whole exercise."""
    rows = []
    for category in ("Directorships", "Shareholdings", "Family and close ties",
                     "Gifts and hospitality"):
        declared = [i.detail for i in declaration.interests if i.category == category]
        detail = "; ".join(declared) if declared else "None"
        rows.append(f'<div class="row"><div class="x"><b>{escape(category)}</b>'
                    f'<small>{escape(detail)}</small></div></div>')
    if declaration.signed:
        controls = (f'<p><span class="p ok">Signed</span> submitted, visible to the board, '
                    'the CEO and the Chief of Staff function.</p>')
    else:
        controls = ('<input type="text" data-interest-detail placeholder="Add an interest — '
                    'the detail, in your words" style="width:100%;margin-bottom:8px">'
                    '<button class="b" data-add-interest>+ Add an interest</button> '
                    '<button class="b dk" data-sign-declaration>Sign and submit</button>')
    exclusions = ""
    if declaration.exclusions:
        exclusions = ('<p class="note">You are currently out of: '
                      + ", ".join(escape(x) for x in declaration.exclusions) + '.</p>')
    content = (
        '<span class="mu">For you · Declare · due January 15</span>'
        f'<h1>Declaration of interest, {declaration.year}</h1>'
        '<p class="mu">Once a year, and again whenever something changes. Every board member, '
        'the CEO and the Chief of Staff function can see the declarations, so everyone is aware.</p>'
        '<div class="card"><h2>Your interests</h2>'
        '<p class="note">List anything that could affect, or look as if it affects, your '
        'judgement on Ihsan&#8217;s work.</p>'
        + "".join(rows) + controls
        + '<p class="note">If an interest touches a deal, you are left out of discussions on '
          'that deal automatically, and the deal is flagged before any meeting.</p></div>'
        + exclusions)
    return portal_chrome(member, content, current_tab="Home")
