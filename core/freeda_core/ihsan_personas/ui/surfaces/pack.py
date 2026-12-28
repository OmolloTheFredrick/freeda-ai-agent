"""The board pack — the same order every time.

Build List §12: nine papers in a fixed order; each marked For decision or
For information, and Read, New, Updated or Coming soon. An updated paper
carries one line on what changed with Show changes, so members do not
reread the whole paper. Inside a paper, Previous paper and Next paper
follow the agenda. Sensitive papers can be marked Online only. Comments
carry the visibility choice, defaulting to Only me.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape

from ...board_pack import PACK_ORDER

from .portal import COMMENT_DEFAULT, COMMENT_VISIBILITY



PAPER_PURPOSES = ("For decision", "For information")
PAPER_STATES = ("read", "new", "updated", "coming-soon")


@dataclass
class Paper:
    key: str                        # one of PACK_ORDER
    title: str
    purpose: str                    # For decision | For information
    state: str                      # read | new | updated | coming-soon
    updated_what_changed: str = ""  # required when state is updated — one line
    online_only: bool = False       # sensitive papers never leave the server

    def validate(self) -> None:
        if self.key not in PACK_ORDER:
            raise ValueError(f"'{self.key}' is not one of the nine pack papers")
        if self.purpose not in PAPER_PURPOSES:
            raise ValueError("every paper is For decision or For information — there is no third mark")
        if self.state not in PAPER_STATES:
            raise ValueError(f"'{self.state}' is not a paper state")
        if self.state == "updated" and not self.updated_what_changed:
            raise ValueError("an updated paper must say what changed in one line — no silent edits")


def render_pack_list(papers: list[Paper]) -> str:
    """The pack in agenda order — the fixed order, not arrival order."""
    by_key = {p.key: p for p in papers}
    rows = []
    state_words = {"read": "Read ✓", "new": "New", "updated": "Updated", "coming-soon": "Coming soon"}
    for key in PACK_ORDER:
        paper = by_key.get(key)
        if paper is None:
            rows.append(f'<li class="paper" data-paper="{escape(key)}" data-state="coming-soon">'
                        f'{escape(key)} — <span class="state">Coming soon</span></li>')
            continue
        paper.validate()
        changed = (f'<span class="what-changed">{escape(paper.updated_what_changed)}</span>'
                   f'<button data-action="show-changes">Show changes</button>'
                   if paper.state == "updated" else "")
        online = '<span class="online-only" data-sensitive="true">Online only</span>' if paper.online_only else ""
        rows.append(
            f'<li class="paper" data-paper="{escape(key)}" data-state="{paper.state}">'
            f'{escape(paper.title)} '
            f'<span class="purpose" data-purpose="{escape(paper.purpose)}">{escape(paper.purpose)}</span>'
            f'<span class="state">{state_words[paper.state]}</span>{changed}{online}</li>')
    return f'<ol class="pack" data-paper-count="9">{"".join(rows)}</ol>'


def render_paper_view(paper: Paper, position: int, member_name: str = "") -> str:
    """Inside a paper: prev/next follow the agenda; the comment box carries
    the visibility choice, defaulting to Only me. Every view is watermarked
    with the member's name — the spec's rule, because a leaked copy should
    name its source."""
    paper.validate()
    watermark = (f'<div class="watermark" data-watermark="true" aria-hidden="true">{escape(member_name)}</div>'
                 if member_name else "")
    prev_link = (f'<a href="#paper" data-nav="previous">Previous paper</a>' if position > 0 else "")
    next_link = (f'<a href="#paper" data-nav="next">Next paper</a>' if position < len(PACK_ORDER) - 1 else "")
    options = "".join(
        f'<option{" selected" if v == COMMENT_DEFAULT else ""}>{escape(v)}</option>'
        for v in COMMENT_VISIBILITY)
    comment_box = (f'<div class="comment-box"><label>Who sees this '
                   f'<select class="visibility" data-default="{COMMENT_DEFAULT}">{options}</select></label>'
                   f'<textarea placeholder="A question is simply a comment"></textarea></div>')
    offline_note = ('<p class="offline-note" data-sensitive="true">Online only — this paper is never kept on the device</p>'
                    if paper.online_only else "")
    return f"""<!doctype html>
<html><head><title>{escape(paper.title)}</title></head>
<body data-surface="pack-paper">
<nav class="paper-nav">{prev_link}{next_link}</nav>
<main data-paper="{escape(paper.key)}">
{watermark}
<h1>{escape(paper.title)}</h1>
<span data-purpose="{escape(paper.purpose)}">{escape(paper.purpose)}</span>
{offline_note}
{comment_box}
</main>
</body></html>"""


def validate_paper_view_html(html: str, member_name: str = "") -> list[str]:
    violations: list[str] = []
    if member_name and escape(member_name) not in html:
        violations.append("the view is not watermarked — a leaked copy would name nobody")
    if 'data-watermark="true"' not in html and member_name:
        violations.append("the watermark is not structural")
    return violations


def validate_pack_html(html: str) -> list[str]:
    violations: list[str] = []
    if 'data-paper-count="9"' not in html:
        violations.append("the pack is exactly nine papers")
    positions = [html.index(f'data-paper="{key}"') for key in PACK_ORDER if f'data-paper="{key}"' in html]
    if len(positions) == len(PACK_ORDER) and positions != sorted(positions):
        violations.append("the pack order is fixed — never reshuffled")
    return violations
