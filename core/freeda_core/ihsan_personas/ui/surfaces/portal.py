"""The board portal — the second view of the same app, as the mockup draws it.

Build List §12: board and committee members see only the portal, never the
agent workspace. Navy. For you: everything waiting for the member, each with
its due date and one button — sign, vote, approve (chairs only), comment,
declare, or read. Minutes are never voted on in the portal: members comment,
the board adopts at the next meeting. The agent never reads members-only
discussions or private notes.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape

PORTAL_NAVY = "#0f1d55"

# the six For-you actions — exactly one button per item, nothing else exists
FOR_YOU_ACTIONS = frozenset({"sign", "vote", "approve", "comment", "declare", "read"})
# minutes are adopted at meetings, never voted on in the portal
NEVER_VOTED = frozenset({"minutes"})

PORTAL_MENU = ("Home", "Meetings", "Documents", "Messages", "Members")

# comment visibility, exactly the spec's three choices; private is the default
COMMENT_VISIBILITY = ("Only me", "People I choose", "Everyone who can see this paper")
COMMENT_DEFAULT = "Only me"


@dataclass
class ForYouItem:
    item_id: str
    what: str
    action: str             # one of FOR_YOU_ACTIONS
    due: str = ""
    kind: str = ""          # e.g. "minutes", "resolution" — minutes may never carry vote

    def validate(self) -> None:
        if self.action not in FOR_YOU_ACTIONS:
            raise ValueError(f"'{self.action}' is not a for-you action — one button, from the six")
        if self.kind in NEVER_VOTED and self.action == "vote":
            raise ValueError("minutes are never voted on in the portal — members comment, the board adopts")


@dataclass
class MemberContext:
    name: str
    groups: tuple[str, ...]         # board / investment committee / audit and risk committee
    is_chair: bool = False
    papers_read: int = 0
    papers_total: int = 0
    unread_messages: int = 0


def portal_chrome(member: MemberContext, content: str, *, current_tab: str = "Home",
                  title: str = "Ihsan board portal") -> str:
    """The navy frame every portal page wears: the brand, the five tabs with
    the unread count on Messages, the search box on every page, Help, and the
    member's name and initials. Members never see the agent workspace."""
    tabs = []
    for entry in PORTAL_MENU:
        on = ' class="on"' if entry == current_tab else ""
        badge = ""
        if entry == "Messages" and member.unread_messages:
            badge = f' <span class="unread">{member.unread_messages}</span>'
        href = "/portal" if entry == "Home" else f"/portal/{entry.lower()}"
        tabs.append(f'<a href="{href}"{on}>{entry}{badge}</a>')
    initials = "".join(part[0] for part in member.name.split()[:2]).upper() or "M"
    return (
        "<!doctype html>\n<html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{escape(title)}</title><link rel=\"stylesheet\" href=\"/static/portal.css\"></head>"
        "<body data-surface=\"board-portal\">"
        "<header><b style=\"margin-right:8px\">Ihsan Fund · Board portal</b>"
        + "".join(tabs)
        + "<input type=\"search\" placeholder=\"Search papers, minutes and documents\">"
          ""
          f"<span class=\"mu\" style=\"color:#c6cdee\">{escape(member.name)} · {escape(initials)}</span>"
          "</header>"
        f"<main>{content}</main>"
        "<script src=\"/static/portal.js\"></script>"
        + '<nav class="ptab">'
        + "".join(
            f'<a href="{"/portal" if e == "Home" else "/portal/" + e.lower()}"'
            f'{" class=\"on\"" if e == current_tab else ""}>{e}</a>'
            for e in PORTAL_MENU)
        + "</nav>"
        "</body></html>")


def render_for_you(items: list[ForYouItem]) -> str:
    destinations = {"sign": "/portal/sign", "declare": "/portal/declare", "read": "/portal/paper",
                    "approve": "/portal/approve", "review": "/portal/approve", "vote": "/portal/sign",
                    "comment": "/portal/paper"}
    rows = []
    for item in items:
        item.validate()
        href = destinations.get(item.action, "/portal")
        rows.append(
            f'<div class="row"><span class="tag">{escape(item.action)}</span>'
            f'<div class="x"><b>{escape(item.what)}</b><small>{escape(item.kind)}</small></div>'
            f'<small>{escape(item.due)}</small>'
            f'<a class="b dk one-button" href="{href}">'
            f'{escape(item.action).capitalize()}</a></div>')
    if not rows:
        return '<div class="card top"><h2>For you</h2><p class="mu">Nothing waiting.</p></div>'
    return ('<div class="card top"><h2>For you · ' + str(len(rows)) + "</h2>"
            + "".join(rows)
            + '<p class="note">Ihsan emails you only when something here needs you, and only once '
              'a day at most. Reminders go after 2 working days.</p></div>')


def render_portal_home(member: MemberContext, items: list[ForYouItem],
                       next_meeting: dict | None = None, *,
                       threads: list[dict] | None = None,
                       papers_html: str = "",
                       updates: list[dict] | None = None) -> str:
    """The portal home as the mockup draws it: the welcome line, the For-you
    card left, the messages rail right — the rail's cards fed when the state
    exists: the threads are the messages page's own, the pack agenda is the
    fixed nine-paper order, the updates are Ihsan's official notices."""
    waiting = f"{len(items)} things are waiting for you" if items else "Nothing is waiting for you"
    when = escape(str(next_meeting.get("when", ""))) if next_meeting else ""
    sub = (f"Next board meeting {when}. <b>{waiting}.</b>" if next_meeting
           else f"<b>{waiting}.</b>")
    left = render_for_you(items)
    progress = ""
    if member.papers_total:
        progress = (f'<p class="reading-progress">You have read {member.papers_read} of '
                    f'{member.papers_total}</p>')
        if member.papers_read < member.papers_total:
            progress += ('<a href="/portal/paper" class="b dk">'
                         'Continue reading</a>')
    rail = ""
    if member.unread_messages:
        thread_rows = "".join(
            f'<div class="row"><div class="x"><b>{escape(str(t.get("title", "")))}</b>'
            f'<small>{escape(str(t.get("last", "")))}</small></div>'
            f'<small class="mu">{escape(str(t.get("when", "")))}</small></div>'
            for t in (threads or [])[:3])
        rail = (f'<div class="card top"><h2>Messages · {member.unread_messages} unread</h2>'
                '<p class="note">Messages to you come first.</p>'
                f'{thread_rows}'
                '<a href="/portal/messages">All messages &#8594;</a></div>')
    meeting = ""
    if next_meeting:
        meeting_title = escape(str(next_meeting.get("title", "Board meeting")))
        meeting_detail = escape(str(next_meeting.get("detail", "")))
        meeting = (f'<div class="card"><h2>{meeting_title}</h2>'
                   f'<p class="mu">{meeting_detail}</p>'
                   '<a class="b dk" href="/portal/day">Join on Teams</a> '
                   '<a href="/portal/meetings">Add to calendar</a></div>')
    pack = ""
    if member.papers_total:
        pack = ('<div class="card"><h2>Board pack</h2>'
                f'<p class="note">Read {member.papers_read} of {member.papers_total} — '
                'papers follow the agenda order; each appears as soon as it is ready. '
                'Saved on your phone and tablet to read without internet.</p>'
                f'{papers_html}</div>')
    coming = ('<div class="card top"><h2>Coming up</h2>'
              '<div class="row"><div class="x"><b>Pack complete</b></div>'
              '<small>January 5; you will get one email</small></div>'
              '<div class="row"><div class="x"><b>Logistics note with your travel</b></div>'
              '<small>January 12, 7 days before the meeting</small></div>'
              '<div class="row"><div class="x"><b>Reading reminder</b></div>'
              '<small>January 16, only if papers are still unread</small></div></div>')
    update_rows = "".join(
        f'<div class="row"><div class="x"><small class="mu">{escape(str(u.get("when", "")))}</small>'
        f'<b>{escape(str(u.get("what", "")))}</b>'
        f'<small>{escape(str(u.get("detail", "")))}</small></div></div>'
        for u in (updates or []))
    updates = ('<div class="card"><h2>Updates from Ihsan</h2>'
               f'{update_rows}'
               '<p class="note">Official notices from Ihsan. Each deal decision appears here '
               'within 7 days. Deals above the committee&#8217;s limits come to you as a '
               'resolution to vote on, with the full memo.</p></div>')
    rail = rail + coming + updates
    content = (f'<h1>Welcome, {escape(member.name)}</h1><p class="mu">{sub}</p>'
               '<div class="two"><div class="g">' + left + meeting + progress + pack + "</div>"
               '<div class="g">' + rail + "</div></div>")
    return portal_chrome(member, content, current_tab="Home")


def validate_portal_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="board-portal"' not in html:
        violations.append("not the board portal")
    if "portal.css" not in html and PORTAL_NAVY not in html:
        violations.append("the portal is navy")
    for entry in PORTAL_MENU:
        if entry not in html:
            violations.append(f"portal menu missing {entry}")
    # the portal never shows agent machinery
    for forbidden in ("Needs you", "Speak", "data-mic", "scan"):
        if forbidden in html:
            violations.append(f"members never see the agent workspace: found '{forbidden}'")
    return violations
