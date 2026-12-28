"""The board portal — the second view of the same app.

Build List §12: board and committee members see only the portal, never the
agent workspace. Navy colour. For you: everything waiting for the member,
each with its due date and one button — sign, vote, approve (chairs only),
comment, declare, or read. Minutes are never voted on in the portal: members
comment, the board adopts at the next meeting. "Continue reading" opens the
next unread paper where the member stopped. The agent never reads members-
only discussions or private notes.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape

PORTAL_NAVY = "#0F1F55"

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


def render_for_you(items: list[ForYouItem]) -> str:
    rows = []
    for item in items:
        item.validate()
        rows.append(
            f'<li class="for-you-item" data-action-kind="{escape(item.action)}">'
            f'<span class="what">{escape(item.what)}</span>'
            f'<span class="due">{escape(item.due)}</span>'
            f'<button class="one-button" data-action="{escape(item.action)}">{escape(item.action).capitalize()}</button></li>')
    return f'<ul class="for-you">{"".join(rows)}</ul>' if rows else '<p class="for-you-empty">Nothing waiting.</p>'


def render_portal_home(member: MemberContext, items: list[ForYouItem],
                       next_meeting: dict | None = None) -> str:
    menu = "".join(
        f'<li data-entry="{escape(e)}">{escape(e)}'
        + (f' <span class="unread">{member.unread_messages}</span>' if e == "Messages" and member.unread_messages else "")
        + "</li>" for e in PORTAL_MENU)
    progress = (f'<p class="reading-progress">You have read {member.papers_read} of {member.papers_total}</p>'
                if member.papers_total else "")
    meeting = ""
    if next_meeting:
        meeting = (f'<section data-panel="next-meeting"><h2>{escape(str(next_meeting.get("title", "Next meeting")))}</h2>'
                   f'<p>{escape(str(next_meeting.get("when", "")))}</p>'
                   f'<a href="#join" data-action="join-teams">Join on Teams</a>'
                   f'<a href="#calendar" data-action="add-to-calendar">add to calendar</a></section>')
    continue_reading = ('<a href="#next-unread" data-action="continue-reading">Continue reading</a>'
                        if member.papers_total and member.papers_read < member.papers_total else "")
    return f"""<!doctype html>
<html><head><title>Ihsan board portal</title></head>
<body data-surface="board-portal" style="--portal-colour:{PORTAL_NAVY}">
<nav class="portal-menu"><ul>{menu}</ul></nav>
<header><h1>Welcome, {escape(member.name)}</h1>
<p>{len(items)} things waiting</p></header>
<main>
{render_for_you(items)}
{meeting}
{progress}
{continue_reading}
</main>
</body></html>"""


def validate_portal_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-surface="board-portal"' not in html:
        violations.append("not the board portal")
    if PORTAL_NAVY not in html:
        violations.append("the portal is navy")
    for entry in PORTAL_MENU:
        if entry not in html:
            violations.append(f"portal menu missing {entry}")
    # the portal never shows agent machinery
    for forbidden in ("Needs you", "Speak", "data-mic", "scan"):
        if forbidden in html:
            violations.append(f"members never see the agent workspace: found '{forbidden}'")
    return violations
