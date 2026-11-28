"""The IDE's four columns stay in their own tracks.

Closing the git panel removes ``#gp`` from the grid (``display:none`` — it is set
when the repo has no git, and when the ⎇ pill hides it). Without an explicit
column for each panel, CSS Grid auto-places the survivors one track to the left:
the editor lands in the 0px ``--gw`` track and the Freeda panel in the wide
``1fr`` track. The editor then disappears, the Freeda panel ignores its own pill
(``--pw`` collapses an empty track at the far right instead), and closing the git
panel grows an empty column beside the chat. A live probe measured exactly that;
pinning each panel to its column fixes it.
"""
from __future__ import annotations

import re

import ide


def _pins(page: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for panel in ("side", "gp", "ed", "fp"):
        m = re.search(r"#" + panel + r"\{grid-column:(\d+)\}", page)
        if m:
            found[panel] = m.group(1)
    return found


def test_every_panel_is_pinned_to_its_own_column():
    pins = _pins(ide.PAGE)
    assert pins == {"side": "1", "gp": "2", "ed": "3", "fp": "4"}


def test_each_panel_gets_a_distinct_column():
    cols = list(_pins(ide.PAGE).values())
    assert len(cols) == len(set(cols)), "two panels share a column"


def test_hiding_a_panel_collapses_its_track_not_its_neighbours():
    page = ide.PAGE
    # the git panel is removed from flow, so its track must be collapsed by class
    assert "body.nog #gp" in page and "display:none" in page
    assert "body.nog #body{--gw:0px}" in page
    # and the Freeda panel is collapsed by its own track, never by display:none
    assert "body.nop #body{--pw:0px}" in page


def test_the_chat_panel_pill_is_labelled_ai_chat():
    """The header pill that toggles the Freeda panel reads "AI Chat"."""
    m = re.search(r'<button[^>]*id="tf"[^>]*>([^<]*)</button>', ide.PAGE)
    assert m, "the chat-panel pill (#tf) is missing from the header"
    assert m.group(1).strip() == "AI Chat"
