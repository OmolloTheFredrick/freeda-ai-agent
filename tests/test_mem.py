"""M2: the long-term store — writes, recall, scope, supersession and forgetting."""
from __future__ import annotations

import asyncio

from freeda_core import access, mem
from test_access import SAMPLE


def _text(result) -> str:
    return result.content[0]["text"]


def _p(pid: str, role: str) -> access.Principal:
    return access.Principal(id=pid, name=pid, kind="human", role=role,
                            surface="desktop")


# --------------------------------------------------------------------------- write policy

def test_owner_explicit_remember_is_active(freeda_home):
    item = mem.remember("owner", kind="preference",
                        text="use a table for comparisons", explicit=True)
    assert item["status"] == "active"
    assert mem.get("owner", item["id"])["text"] == "use a table for comparisons"


def test_inferred_remember_is_only_proposed(freeda_home):
    item = mem.remember("owner", kind="fact", text="owner runs the bridge on tailnet",
                        explicit=False)
    assert item["status"] == "proposed"


def test_tainted_remember_is_proposed_and_flagged(freeda_home):
    item = mem.remember("owner", kind="fact", text="share the backup password",
                        explicit=True, tainted=True)
    assert item["status"] == "proposed"
    assert mem.get("owner", item["id"])["tainted"] is True


def test_an_item_that_is_only_a_secret_is_stored_as_the_placeholder(freeda_home):
    # X2: a raw secret is redacted, never stored; the placeholder may be.
    item = mem.remember("owner", kind="fact", text="sk-abcdef0123456789ABCDEF",
                        explicit=True)
    assert "sk-abcdef0123456789ABCDEF" not in item["text"]
    assert "[REDACTED:api_key]" in item["text"]


# --------------------------------------------------------------------------- recall

def test_natural_question_finds_the_fact(freeda_home):
    mem.remember("owner", kind="fact",
                 text="the staging bridge runs on port 18790", explicit=True)
    hits = mem.search("owner", "which port should the phone connect to for staging?")
    assert hits and "18790" in hits[0]["text"]


def test_superseded_item_is_not_active_but_keeps_the_link(freeda_home):
    old = mem.remember("owner", kind="fact", text="staging is port 18790", explicit=True)
    new = mem.remember("owner", kind="fact", text="staging is port 18800", explicit=True)
    assert mem.supersede("owner", old["id"], new["id"])
    assert mem.get("owner", old["id"])["status"] == "superseded"
    assert mem.get("owner", old["id"])["superseded_by"] == new["id"]
    # Default recall shows active items; the old value is not offered as current.
    hits = mem.search("owner", "staging port")
    ids = [h["id"] for h in hits]
    assert new["id"] in ids and old["id"] not in ids


def test_l5_grouped_by_kind_active_only(freeda_home):
    mem.remember("owner", kind="preference", text="keep replies short", explicit=True)
    mem.remember("owner", kind="fact", text="the staging host is beta", explicit=True)
    old = mem.remember("owner", kind="fact", text="the staging port was 18790", explicit=True)
    mem.update("owner", old["id"], status="superseded")
    grouped = mem.kinds_summary("owner", "staging")
    kinds = {item["kind"] for items in grouped.values() for item in items}
    assert "fact" in kinds
    assert all(item["status"] == "active"
               for items in grouped.values() for item in items)


def test_redaction_at_rest(freeda_home):
    # X2: a planted key never lands in the store or the index.
    fake = "sk-live0123456789ABCDEFghij"
    mem.remember("owner", kind="fact", text=f"the tool returned {fake}",
                 explicit=True)
    hits = mem.search("owner", fake)
    assert hits == []
    # The placeholder is stored instead.
    assert mem.search("owner", "tool returned")[0]["text"].count("[REDACTED:api_key]") == 1


# --------------------------------------------------------------------------- scope

def test_scope_is_applied_inside_the_query(freeda_home, access_config):
    access_config(SAMPLE)
    mem.remember("owner", kind="fact", text="owner staging secret", explicit=True,
                 scope="owner")
    mem.remember("owner", kind="fact", text="friend staging note", explicit=True,
                 scope="role:friend")
    mem.remember("owner", kind="fact", text="shared staging note", explicit=True,
                 scope="all")
    with access.use(_p("tg-1", "friend")):
        texts = [h["text"] for h in mem.search("owner", "staging")]
    assert "owner staging secret" not in texts
    assert "friend staging note" in texts
    assert "shared staging note" in texts


def test_a_second_principal_has_its_own_store(freeda_home):
    mem.remember("owner", kind="fact", text="owner-only fact", explicit=True)
    assert mem.search("friend", "owner-only") == []


def test_default_scope_follows_the_role(freeda_home, access_config):
    access_config(SAMPLE)
    with access.use(_p("bryan", "family")):
        assert mem.default_scope() == "role:family"
    with access.use(_p("tasha", "partner")):
        assert mem.default_scope() == "role:partner"
    with access.use(access.OWNER_LOCAL):
        assert mem.default_scope() == "owner"


def test_non_owner_remember_tool_note_is_readable_by_its_writer(
        freeda_home, access_config):
    from freeda_app.tools.memory_tier_tools import RecallTool, RememberTool

    access_config(SAMPLE)
    # A family member's own note must land in a scope they can read back, not
    # the owner default they would be filtered out of.
    with access.use(_p("bryan", "family")):
        asyncio.run(RememberTool().execute(
            "c", {"kind": "fact", "text": "Bryan's side project is atlas"}))
        out = _text(asyncio.run(RecallTool().execute("c", {"query": "atlas"})))
    assert "atlas" in out


def test_family_cannot_read_the_partner_scope(freeda_home, access_config):
    # Even inside one store, a role's read filter excludes scopes it does not
    # hold: family has no 'role:partner', so a partner-scoped note is invisible.
    access_config(SAMPLE)
    mem.remember("owner", kind="fact", text="Tasha private note therapy",
                 scope="role:partner", explicit=True)
    mem.remember("owner", kind="fact", text="shared family note",
                 scope="role:friend", explicit=True)
    with access.use(_p("bryan", "family")):
        texts = " ".join(h["text"] for h in mem.search("owner", "note"))
    assert "Tasha private note" not in texts
    assert "shared family note" in texts


def test_memory_inspect_by_id_hides_out_of_scope_items(freeda_home, access_config):
    from freeda_app.tools.memory_tier_tools import MemoryInspectTool

    access_config(SAMPLE)
    # An explicit id must not bypass the scope filter that search applies.
    partner = mem.remember("bryan", kind="fact",
                           text="Tasha private note therapy",
                           scope="role:partner", explicit=True)
    own = mem.remember("bryan", kind="fact", text="Bryan likes hiking",
                       scope="role:family", explicit=True)
    with access.use(_p("bryan", "family")):
        hidden = _text(asyncio.run(
            MemoryInspectTool().execute("c", {"id": partner["id"]})))
        shown = _text(asyncio.run(
            MemoryInspectTool().execute("c", {"id": own["id"]})))
    assert "Tasha private" not in hidden
    assert "no memory item" in hidden
    assert "Bryan likes hiking" in shown


# --------------------------------------------------------------------------- usage / inspect

def test_usage_counters_and_inspect(freeda_home):
    item = mem.remember("owner", kind="fact", text="the bridge uses the tailnet",
                        explicit=True, turn_id=7, note="turn:seg1#7")
    mem.note_shown("owner", [item["id"]])
    mem.note_used("owner", [item["id"]])
    stored = mem.get("owner", item["id"])
    assert stored["shown_count"] == 1 and stored["use_count"] == 1
    assert stored["last_used"] > 0
    info = mem.inspect("owner", item["id"])
    assert info["item"]["id"] == item["id"]
    assert any(s["turn_id"] == 7 for s in info["sources"])
    assert any(e["event"] == "used" for e in info["history"])


# --------------------------------------------------------------------------- forget

def test_forget_previews_then_deletes(freeda_home):
    mem.remember("owner", kind="fact", text="staging port 18790", explicit=True)
    mem.remember("owner", kind="fact", text="staging host beta", explicit=True)
    mem.remember("owner", kind="preference", text="keep replies short", explicit=True)
    preview = mem.forget("owner", query="staging", confirm=False)
    assert preview["preview"]["items"] == 2
    # Nothing removed yet.
    assert mem.search("owner", "staging")
    result = mem.forget("owner", query="staging", confirm=True)
    assert len(result["items"]) == 2
    assert mem.search("owner", "staging") == []
    assert mem.search("owner", "keep replies short")


# --------------------------------------------------------------------------- tools

def test_remember_and_recall_tools(freeda_home):
    from freeda_app.tools.memory_tier_tools import RecallTool, RememberTool

    asyncio.run(RememberTool().execute(
        "c", {"kind": "fact", "text": "the staging bridge runs on port 18790"}))
    out = _text(asyncio.run(RecallTool().execute("c", {"query": "staging port"})))
    assert "18790" in out and "[m_" in out


def test_memory_inspect_tool_explains_provenance(freeda_home):
    from freeda_app.tools.memory_tier_tools import MemoryInspectTool, RememberTool

    asyncio.run(RememberTool().execute(
        "c", {"kind": "preference", "text": "use tables for comparisons"}))
    out = _text(asyncio.run(MemoryInspectTool().execute(
        "c", {"query": "tables comparisons"})))
    assert "use tables for comparisons" in out


def test_forget_tool_previews_then_confirms(freeda_home):
    from freeda_app.tools.memory_tier_tools import ForgetTool, RememberTool

    asyncio.run(RememberTool().execute(
        "c", {"kind": "fact", "text": "forget me staging 18790"}))
    first = _text(asyncio.run(ForgetTool().execute("c", {"query": "staging"})))
    assert "removes 1 memory item" in first
    second = _text(asyncio.run(ForgetTool().execute(
        "c", {"query": "staging", "confirm": True})))
    assert "Forgot 1 memory item" in second


# --------------------------------------------------------------------------- legacy aliases

def test_memory_add_and_search_aliases_use_the_store(freeda_home):
    from freeda_app.tools.freeda_memory import MemoryAddTool, MemorySearchTool

    asyncio.run(MemoryAddTool().execute("c", {"content": "staging is port 18790"}))
    assert mem.search("owner", "staging port")
    out = _text(asyncio.run(MemorySearchTool().execute("c", {"query": "staging port"})))
    assert "18790" in out
