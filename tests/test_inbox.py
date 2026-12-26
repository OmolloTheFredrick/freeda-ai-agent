"""M4: batch review of memory proposals through the inbox tools."""
from __future__ import annotations

import asyncio

from freeda_core import extract, mem


def _text(result) -> str:
    return result.content[0]["text"]


def _list():
    from freeda_app.tools.memory_tier_tools import MemoryInboxListTool

    return _text(asyncio.run(MemoryInboxListTool().execute("c", {})))


def _resolve(mem_id, *, accept, text=None):
    from freeda_app.tools.memory_tier_tools import MemoryInboxResolveTool

    args = {"id": mem_id, "accept": accept}
    if text is not None:
        args["text"] = text
    return _text(asyncio.run(MemoryInboxResolveTool().execute("c", args)))


def test_empty_inbox_says_so(freeda_home):
    assert "empty" in _list()


def test_inferred_proposal_shows_up_then_accepts(freeda_home):
    extract.from_turn("owner",
                      user_text="I always seem to run the bridge on the tailnet.")
    listing = _list()
    assert "1 proposal" in listing and "tailnet" in listing
    proposal = mem.proposed("owner")[0]
    assert proposal["status"] == "proposed"
    out = _resolve(proposal["id"], accept=True)
    assert "Accepted" in out
    assert mem.get("owner", proposal["id"])["status"] == "active"
    # The inbox is now empty and it is offered as an active fact.
    assert "empty" in _list()
    assert mem.search("owner", "tailnet", statuses=("active",))


def test_reject_keeps_the_record_out_of_recall(freeda_home):
    extract.from_turn("owner", user_text="I always seem to prefer dark mode.")
    proposal = mem.proposed("owner")[0]
    assert "Rejected" in _resolve(proposal["id"], accept=False)
    assert mem.get("owner", proposal["id"])["status"] == "rejected"
    assert not mem.proposed("owner")
    assert mem.search("owner", "dark mode", statuses=("active",)) == []


def test_accept_can_edit_the_wording(freeda_home):
    extract.from_turn("owner", user_text="I usually reply in long paragraphs.")
    proposal = mem.proposed("owner")[0]
    _resolve(proposal["id"], accept=True, text="reply in short paragraphs")
    item = mem.get("owner", proposal["id"])
    assert item["status"] == "active"
    assert item["text"] == "reply in short paragraphs"


def test_accepting_a_correction_applies_the_supersede(freeda_home):
    old = mem.remember("owner", kind="fact", text="staging is port 18790",
                       explicit=True)
    # A correction made on a tainted turn is only a proposal, flagged to
    # replace the item it refers to.
    result = extract.from_turn(
        "owner", user_text="Staging moved to port 18800.", tainted=True,
        recalled=[{"id": old["id"], "kind": "fact", "text": old["text"]}])
    proposal = result["proposed"][0]
    assert proposal["tainted"] is True
    listing = _list()
    assert f"would supersede {old['id']}" in listing
    out = _resolve(proposal["id"], accept=True)
    assert "superseded" in out
    assert mem.get("owner", old["id"])["status"] == "superseded"
    assert mem.get("owner", proposal["id"])["status"] == "active"
    hits = mem.search("owner", "staging port", statuses=("active",))
    assert hits and "18800" in hits[0]["text"]


def test_resolve_rejects_an_unknown_id(freeda_home):
    out = _resolve("m_nope", accept=True)
    assert "no memory item" in out
