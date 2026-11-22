"""M7: prospective memory — intents fire on a trigger, then retire (X5)."""
from __future__ import annotations

from freeda_core import mem, retrieve


def _intent(**kwargs):
    return mem.remember("owner", kind="intent", explicit=True, **kwargs)


def test_keyword_intent_fires_once_then_retires(freeda_home, isolated_transcripts):
    item = _intent(text="remind me to refresh the atlas", trigger="keyword:atlas")
    first = retrieve.for_turn("open the atlas project", "owner")
    assert "remind me to refresh the atlas" in first
    assert mem.get("owner", item["id"])["status"] == "done"
    # Retired: a second matching turn does not mention it again.
    second = retrieve.for_turn("open the atlas project again", "owner")
    assert "remind me to refresh the atlas" not in second


def test_repeat_intent_keeps_firing(freeda_home, isolated_transcripts):
    item = _intent(text="drink some water", trigger="keyword:atlas", repeat=True)
    for _ in range(2):
        assert "drink some water" in retrieve.for_turn("the atlas is open", "owner")
    assert mem.get("owner", item["id"])["status"] == "active"


def test_project_intent_fires_only_in_that_project(freeda_home, isolated_transcripts):
    item = _intent(text="refresh the project atlas", trigger="project:freeda-ai")
    other = retrieve.for_turn("where were we?", "owner", project="/work/other")
    assert "refresh the project atlas" not in other
    assert mem.get("owner", item["id"])["status"] == "active"   # did not fire
    here = retrieve.for_turn("where were we?", "owner", project="/work/freeda-ai")
    assert "refresh the project atlas" in here
    assert mem.get("owner", item["id"])["status"] == "done"


def test_date_intent_fires_when_due(freeda_home, isolated_transcripts):
    due = _intent(text="renew the domain today", trigger="date:2020-01-01")
    later = _intent(text="future review", trigger="date:2999-01-01")
    block = retrieve.for_turn("what is due?", "owner")
    assert "renew the domain today" in block
    assert "future review" not in block
    assert mem.get("owner", due["id"])["status"] == "done"
    assert mem.get("owner", later["id"])["status"] == "active"


def test_an_intent_whose_trigger_is_absent_stays_active(freeda_home,
                                                       isolated_transcripts):
    item = _intent(text="refresh the atlas", trigger="keyword:atlas")
    assert "refresh the atlas" not in retrieve.for_turn("unrelated work", "owner")
    assert mem.get("owner", item["id"])["status"] == "active"


def test_a_done_intent_is_not_recalled(freeda_home, isolated_transcripts):
    item = _intent(text="refresh the atlas", trigger="keyword:atlas")
    retrieve.for_turn("the atlas", "owner")
    ids = [row["id"] for row in mem.search("owner", "atlas")]
    assert item["id"] not in ids