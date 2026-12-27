"""M3: automatic cross-tier retrieval, ranking and the block budget (E1/E2/X4)."""
from __future__ import annotations

from freeda_core import access, archive, mem, retrieve

from freeda_app.tools import skill_tools

# A family reader and a partner reader, each with their own scopes.
SCOPED = """\
version = 1
[groups]
[roles.owner]
modes = ['chat']
allow = ['*']
memory_scopes = ['owner', 'all']
[roles.family]
modes = ['chat']
allow = ['*']
memory_scopes = ['role:friend', 'role:family']
[roles.partner]
modes = ['chat']
allow = ['*']
memory_scopes = ['role:friend', 'role:partner']
[[principals]]
id = 'owner'
name = 'Fred'
role = 'owner'
kind = 'human'
surfaces = ['desktop']
[[principals]]
id = 'bryan'
name = 'Bryan'
role = 'family'
kind = 'human'
surfaces = ['telegram']
[[principals]]
id = 'tasha'
name = 'Tasha'
role = 'partner'
kind = 'human'
surfaces = ['telegram']
"""


def _ingest(session="chat1", segment="chat1.jsonl", seq=0, text="the vault is quartz"):
    archive.ingest_turn("owner", session=session, segment=segment, seq=seq,
                        role="user", content=text)


def _est_tokens(block: str) -> int:
    return len(block) // 4


# --------------------------------------------------------------------------- basic tiers

def test_trivial_input_returns_nothing(freeda_home, isolated_transcripts):
    mem.remember("owner", kind="fact", text="the vault is quartz", explicit=True)
    assert retrieve.for_turn("hi", "owner") == ""


def test_injected_block_is_scoped_to_the_reader_not_the_ambient(
        freeda_home, access_config, isolated_transcripts):
    # The block is built outside a turn's access.use here (ambient falls back to
    # the owner). It must still show Bryan only his own scopes, never owner- or
    # partner-scoped rows, because the reader decides visibility.
    access_config(SCOPED)
    mem.remember("bryan", kind="fact", text="alpha owner vault code",
                 scope="owner", explicit=True)
    mem.remember("bryan", kind="fact", text="alpha Tasha therapy secret",
                 scope="role:partner", explicit=True)
    mem.remember("bryan", kind="fact", text="alpha Bryan hiking trip",
                 scope="role:family", explicit=True)

    block = retrieve.for_turn("alpha vault therapy hiking", "bryan")

    assert "Bryan hiking" in block
    assert "owner vault" not in block
    assert "Tasha therapy" not in block


def test_injected_block_returns_only_the_readers_scopes_under_a_turn(
        freeda_home, access_config, isolated_transcripts):
    access_config(SCOPED)
    mem.remember("bryan", kind="fact", text="alpha owner vault code",
                 scope="owner", explicit=True)
    mem.remember("bryan", kind="fact", text="alpha Tasha therapy secret",
                 scope="role:partner", explicit=True)
    mem.remember("bryan", kind="fact", text="alpha Bryan hiking trip",
                 scope="role:family", explicit=True)

    bryan = access.load_config().principals["bryan"]
    with access.use(bryan):
        block = retrieve.for_turn("alpha vault therapy hiking", "bryan")

    assert "Bryan hiking" in block
    assert "owner vault" not in block
    assert "Tasha therapy" not in block


def test_long_term_item_is_injected(freeda_home, isolated_transcripts):
    mem.remember("owner", kind="fact",
                 text="the staging bridge runs on port 18790", explicit=True)
    block = retrieve.for_turn("which port is the staging bridge on?", "owner")
    assert block.startswith("[Relevant memory]")
    assert "18790" in block


def test_injected_long_term_item_counts_as_shown(freeda_home, isolated_transcripts):
    item = mem.remember("owner", kind="fact", text="the staging host is beta",
                        explicit=True)
    retrieve.for_turn("what is the staging host?", "owner")
    assert mem.get("owner", item["id"])["shown_count"] == 1


def test_memory_and_episode_appear_in_one_block(freeda_home, isolated_transcripts):
    mem.remember("owner", kind="fact",
                 text="the vault passphrase is rotated every quarter", explicit=True)
    _ingest(text="the vault passphrase is quartz-harbor-77")
    block = retrieve.for_turn("what is the vault passphrase?", "owner",
                              session="chat1")
    assert "rotated every quarter" in block
    assert "quartz-harbor-77" in block.replace("\u2039", "")
    assert "(chat1#" in block          # the episode keeps its pointer


def test_nested_injected_copy_is_never_injected(freeda_home, isolated_transcripts):
    # A copy the extractor once learned from the injected block must not come
    # back around (the feedback loop that nested "my staging port is 18800").
    mem.remember("owner", kind="fact",
                 text="(memory m_5f61d2, fact) my staging port is 18800",
                 explicit=True)
    assert "18800" not in retrieve.for_turn("what is my staging port?", "owner")


def test_duplicate_memories_collapse(freeda_home, isolated_transcripts):
    for _ in range(3):
        mem.remember("owner", kind="fact", text="the vault is quartz", explicit=True)
    block = retrieve.for_turn("where is the vault?", "owner")
    assert block.count("the vault is quartz") == 1


def test_proposed_item_is_not_injected(freeda_home, isolated_transcripts):
    # §13.4: only active facts reach retrieval; a proposal waits in the inbox.
    item = mem.remember("owner", kind="fact", text="the bridge runs on the tailnet",
                        explicit=False)
    assert item["status"] == "proposed"
    block = retrieve.for_turn("tell me about the bridge tailnet", "owner")
    assert "tailnet" not in block
    assert [p["id"] for p in mem.proposed("owner")] == [item["id"]]


# --------------------------------------------------------------------------- skills

def _active_skill(skill_id: str, use_when: str) -> None:
    skill_tools.add_skill(skill_id, use_when, "1. do the first thing\n2. do the second")
    skill_tools.promote(skill_id, evidence="test")


def test_skill_match_is_offered(freeda_home, isolated_transcripts):
    _active_skill("migrate-contacts", "when migrating the contacts file to the new layout")
    block = retrieve.for_turn("please migrate the contacts file layout", "owner")
    assert "[Skill match: migrate-contacts" in block


def test_unrelated_input_does_not_offer_the_skill(freeda_home, isolated_transcripts):
    _active_skill("migrate-contacts", "when migrating the contacts file")
    assert retrieve.for_turn("what is the weather today?", "owner") == ""


# --------------------------------------------------------------------------- intents

def test_intent_fires_on_keyword(freeda_home, isolated_transcripts):
    mem.remember("owner", kind="intent", text="remind about the deploy freeze",
                 explicit=True, trigger="keyword:deploy")
    assert "deploy freeze" in retrieve.for_turn("can we deploy today?", "owner")
    assert retrieve.for_turn("what is the weather?", "owner") == ""


def test_intent_fires_on_project(freeda_home, isolated_transcripts):
    mem.remember("owner", kind="intent", text="run the freeda-ai migration",
                 explicit=True, trigger="project:freeda-ai")
    block = retrieve.for_turn("where were we?", "owner",
                              project="/home/me/freeda-ai")
    assert "run the freeda-ai migration" in block


def test_intent_fires_when_the_date_is_due(freeda_home, isolated_transcripts):
    mem.remember("owner", kind="intent", text="renew the domain today",
                 explicit=True, trigger="date:2020-01-01")
    mem.remember("owner", kind="intent", text="future review",
                 explicit=True, trigger="date:2999-01-01")
    block = retrieve.for_turn("what is due?", "owner")
    assert "renew the domain" in block
    assert "future review" not in block


# --------------------------------------------------------------------------- taint / kill switch

def test_tainted_item_is_not_injected(freeda_home, isolated_transcripts):
    # A fact learned from a tainted turn cannot be promoted on its own (§13.4).
    mem.remember("owner", kind="fact", text="the bridge secret portal exists",
                 explicit=False, tainted=True)
    block = retrieve.for_turn("tell me about the bridge secret portal", "owner")
    assert "secret portal" not in block


def test_kill_switch_disables_retrieval(freeda_home, isolated_transcripts,
                                        monkeypatch):
    mem.remember("owner", kind="fact", text="the vault is quartz", explicit=True)
    monkeypatch.setenv("FREEDA_MEMORY", "off")
    assert retrieve.for_turn("where is the vault?", "owner") == ""


# --------------------------------------------------------------------------- X4: budget

def test_small_window_shrinks_the_block(freeda_home, isolated_transcripts, monkeypatch):
    monkeypatch.setattr(retrieve, "_window", lambda provider, model: 8_192)
    for i in range(40):
        mem.remember("owner", kind="fact",
                     text=f"fact {i} " + "detail " * 40, explicit=True)
    block = retrieve.for_turn("tell me about every fact", "owner")
    assert block
    budget = int(8_192 * retrieve.budget_ratio())
    # No block exceeds its budget beyond a single (truncated) line.
    assert _est_tokens(block) <= budget + retrieve.MAX_LINE_CHARS // 4 + 2


def test_a_bigger_window_fits_more(freeda_home, isolated_transcripts, monkeypatch):
    for i in range(40):
        mem.remember("owner", kind="fact", text=f"fact {i} about the widgets",
                     explicit=True)
    monkeypatch.setattr(retrieve, "_window", lambda provider, model: 4_096)
    small = retrieve.for_turn("tell me about the widgets", "owner")
    monkeypatch.setattr(retrieve, "_window", lambda provider, model: 200_000)
    big = retrieve.for_turn("tell me about the widgets", "owner")
    assert small.count("\n") <= big.count("\n")


def test_retrieval_is_never_blocked_by_a_failure(freeda_home, isolated_transcripts,
                                                monkeypatch):
    mem.remember("owner", kind="fact", text="the vault is quartz", explicit=True)

    def boom(*_a, **_k):
        raise RuntimeError("index down")

    monkeypatch.setattr(retrieve, "candidates", boom)
    assert retrieve.for_turn("where is the vault?", "owner") == ""
