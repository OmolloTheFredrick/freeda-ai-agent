"""Phase 8a (§15.1–§15.2): the agent-tier schema and computed narrowing.

Every test points ``FREEDA_HOME`` at a throwaway dir (the shared fixture) so the
real ``~/.freeda/config`` is never read.
"""
from __future__ import annotations

import pytest

from freeda_core import access, agents, policy

from test_access import SAMPLE

SPEC = """\
version = 1
max_depth = 3

[tiers.main]
tools = ['*']
memory_scopes = ['owner', 'all']
approvals = 'owner'
spawn = { max_children = 4, max_concurrent = 2 }
limits = { tokens = 200000, seconds = 1800 }

[tiers.sub]
tools = ['read_file', 'web_fetch', 'run_tests']
deny = ['web_*']
memory_scopes = ['all']
approvals = 'bubble'
spawn = { max_children = 2, max_concurrent = 1 }
limits = { tokens = 60000, seconds = 600 }

[tiers.leaf]
tools = ['read_file', 'danger_tool']
memory_scopes = ['role:friend']
approvals = 'bubble'
spawn = { max_children = 0 }
limits = { tokens = 20000, seconds = 300 }
"""

DEPTH = """\
version = 1
max_depth = 1

[tiers.main]
tools = ['*']
approvals = 'owner'
spawn = { max_children = 2 }

[tiers.mid]
tools = ['*']
spawn = { max_children = 1 }
"""

BUDGET = """\
version = 1
max_depth = 3

[tiers.main]
tools = ['*']
spawn = { max_children = 1 }

[tiers.mid]
tools = ['*']
spawn = { max_children = 0 }
"""


@pytest.fixture
def agents_config(freeda_home):
    def write(text: str) -> None:
        path = freeda_home / "config" / "agents.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        agents.clear_cache()

    yield write
    agents.clear_cache()


# --------------------------------------------------------------------------- load

def test_no_file_is_none(freeda_home):
    assert agents.load_policy() is None


def test_parse_spec_fixture(agents_config):
    agents_config(SPEC)
    cfg = agents.load_policy()
    assert cfg is not None
    assert cfg.max_depth == 3
    assert set(cfg.tiers) == {"main", "sub", "leaf"}
    sub = cfg.tiers["sub"]
    assert sub.max_children == 2 and sub.max_concurrent == 1
    assert sub.tokens == 60_000 and sub.seconds == 600


def test_bad_files_are_refused(agents_config):
    for text in ("version = 2\n[tiers.main]\ntools=['*']",
                 "version = 1\n[tiers.main]\nnope = 1",
                 "version = 1\n[tiers.main]\ntools = 'nope'",
                 "version = 1\n[tiers.other]\ntools = ['*']"):
        agents_config(text)
        with pytest.raises(agents.AgentPolicyError):
            agents.load_policy()


def test_root_tier_must_exist(agents_config):
    agents_config("version = 1\nroot = 'ghost'\n[tiers.main]\ntools=['*']")
    with pytest.raises(agents.AgentPolicyError):
        agents.load_policy()


# --------------------------------------------------------------------------- narrowing

def _grant(agents_config, text=SPEC):
    agents_config(text)
    return agents.root_grant(agents.load_policy())


def test_root_grant_reads_the_main_tier(agents_config):
    root = _grant(agents_config)
    assert root.tier == "main" and root.depth == 0
    assert root.allow == ("*",)
    assert root.approvals == "owner"
    assert root.max_children == 4
    assert root.allows("anything") is True


def test_child_is_narrowed_and_approvals_bubble(agents_config):
    agents_config(SPEC)
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)
    sub = agents.spawn(cfg, root, "sub")
    assert sub.depth == 1 and sub.parent == "main" and sub.path == "main.sub"
    assert sub.approvals == "bubble"                 # a sub-agent never approves
    assert sub.max_children == min(2, 4 - 1)         # one parent slot consumed
    assert sub.max_concurrent == 1
    assert "web_*" in sub.deny                        # deny wins over the allow
    assert sub.allows("read_file") is True
    assert sub.allows("web_fetch") is False


def test_a_child_cannot_exceed_its_parent(agents_config):
    # The §15.2 acceptance test: leaf's own tier grants danger_tool, but its
    # parent (sub) does not, so leaf must not get it.
    agents_config(SPEC)
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)
    sub = agents.spawn(cfg, root, "sub")
    leaf = agents.spawn(cfg, sub, "leaf")
    assert "danger_tool" in leaf.allow               # leaf's tier names it
    assert leaf.allows("danger_tool") is False       # ...but sub lacks it
    assert leaf.allows("read_file") is True
    assert leaf.denial_reason("danger_tool").startswith("tier 'sub'")


def test_no_self_escalation_at_any_tier(agents_config):
    # Even a leaf whose tier names agents_* cannot use it, and neither can main.
    text = SPEC.replace("danger_tool", "agents_schema_set")
    agents_config(text)
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)                    # main allows '*'
    leaf = agents.spawn(cfg, agents.spawn(cfg, root, "sub"), "leaf")
    for grant in (root, leaf):
        assert grant.allows("agents_schema_set") is False
        assert "self-escalation" in grant.denial_reason("agents_schema_set")


def test_memory_scopes_intersect(agents_config):
    agents_config(SPEC)
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)                    # scopes owner, all
    sub = agents.spawn(cfg, root, "sub")             # all (a subset of owner+all)
    leaf = agents.spawn(cfg, sub, "leaf")            # role:friend (a subset of all)
    assert sub.memory_scopes == ("all",)
    assert leaf.memory_scopes == ("role:friend",)


def test_a_child_cannot_widen_memory_scopes(agents_config):
    text = ("version = 1\n[tiers.main]\ntools=['*']\nmemory_scopes=['owner']\n"
            "spawn={max_children=1}\n[tiers.wide]\ntools=['*']\n"
            "memory_scopes=['all','role:friend']\nspawn={max_children=0}")
    agents_config(text)
    cfg = agents.load_policy()
    child = agents.spawn(cfg, agents.root_grant(cfg), "wide")
    assert child.memory_scopes == ()                 # neither scope is the parent's


# --------------------------------------------------------------------------- depth & budget

def test_depth_past_max_is_refused_with_the_gate(agents_config):
    agents_config(DEPTH)
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)
    mid = agents.spawn(cfg, root, "mid")             # depth 1 ≤ 1
    with pytest.raises(agents.SpawnRefused) as excinfo:
        agents.spawn(cfg, mid, "mid")                # depth 1+1 = 2 > 1
    assert excinfo.value.gate == "depth"
    ok, reason = agents.can_spawn(cfg, mid, "mid")
    assert ok is False and reason.startswith("depth:")


def test_a_spent_child_budget_refuses(agents_config):
    agents_config(BUDGET)                            # mid has max_children = 0
    cfg = agents.load_policy()
    mid = agents.spawn(cfg, agents.root_grant(cfg), "mid")
    with pytest.raises(agents.SpawnRefused) as excinfo:
        agents.spawn(cfg, mid, "mid")
    assert excinfo.value.gate == "spawn"


# --------------------------------------------------------------------------- groups

def test_builtin_read_only_group_expands(agents_config):
    agents_config("version = 1\n[tiers.main]\ntools = ['@read_only']\nspawn = {max_children = 1}")
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)
    assert "recall" in root.allow and "identity_get" in root.allow
    assert root.allows("recall") is True
    assert root.allows("exec") is False


def test_access_groups_override_builtins(agents_config, access_config):
    access_config(SAMPLE.replace(
        "read_only = ['*_get', '*_search', 'list_*', 'recall_*']",
        "read_only = ['alpha_tool']"))
    agents_config("version = 1\n[tiers.main]\ntools = ['@read_only']\nspawn = {max_children = 1}")
    cfg = agents.load_policy()
    root = agents.root_grant(cfg)
    assert root.allow == ("alpha_tool",)


# --------------------------------------------------------------------------- policy gate

def test_policy_gate_uses_the_agent_grant(agents_config, access_config):
    access_config(SAMPLE)
    acl = access.load_config()
    agents_config(SPEC)
    cfg = agents.load_policy()
    leaf = agents.spawn(cfg, agents.spawn(cfg, agents.root_grant(cfg), "sub"), "leaf")

    allowed = policy.decide("read_file", mode="chat", principal=access.OWNER_LOCAL,
                            config=acl, agent=leaf)
    assert allowed.allowed and allowed.gate == "none"

    blocked = policy.decide("danger_tool", mode="chat", principal=access.OWNER_LOCAL,
                            config=acl, agent=leaf)
    assert not blocked.allowed and blocked.gate == "agent"
    assert "sub" in blocked.reason


def test_explain_shape(agents_config):
    agents_config(SPEC)
    cfg = agents.load_policy()
    info = agents.explain(agents.root_grant(cfg))
    assert info["tier"] == "main" and info["depth"] == 0
    assert info["approvals"] == "owner"
    assert info["allow"] == ["*"]
