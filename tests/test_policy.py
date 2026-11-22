from __future__ import annotations

from freeda_core import access, policy

from test_access import SAMPLE


def _cfg(access_config):
    access_config(SAMPLE)
    return access.load_config()


def _p(pid, role, surface):
    return access.Principal(id=pid, name=pid, kind="human", role=role, surface=surface)


# --- compatibility mode -----------------------------------------------------

def test_compat_owner_allowed(freeda_home):
    d = policy.decide("jira_create", mode="chat", principal=access.OWNER_LOCAL, config=None)
    assert d.allowed and d.gate == "none"


def test_compat_non_owner_denied(freeda_home):
    d = policy.decide("jira_create", mode="chat",
                      principal=_p("g", "guest", "telegram"), config=None)
    assert not d.allowed and d.gate == "role"


# --- sample config ----------------------------------------------------------

def test_owner_allows_everything(access_config):
    cfg = _cfg(access_config)
    for tool in ("jira_create", "master_get", "identity_get"):
        assert policy.decide(tool, mode="work", principal=access.OWNER_LOCAL, config=cfg).allowed


def test_friend_read_only_allow_and_deny_beats_allow(access_config):
    cfg = _cfg(access_config)
    friend = _p("tg-1", "friend", "telegram")
    assert policy.decide("identity_get", mode="chat", principal=friend, config=cfg).allowed
    denied = policy.decide("master_get", mode="chat", principal=friend, config=cfg)
    assert not denied.allowed and denied.gate == "role"
    not_allowed = policy.decide("jira_create", mode="chat", principal=friend, config=cfg)
    assert not not_allowed.allowed and not_allowed.gate == "role"


def test_friend_mode_gate(access_config):
    cfg = _cfg(access_config)
    friend = _p("tg-1", "friend", "telegram")
    d = policy.decide("identity_get", mode="work", principal=friend, config=cfg)
    assert not d.allowed and d.gate == "role"


def test_guest_group_deny_excludes_identity_get(access_config):
    cfg = _cfg(access_config)
    guest = _p("g", "guest", "telegram")
    d = policy.decide("identity_get", mode="chat", principal=guest, config=cfg)
    assert not d.allowed and d.gate == "role"


def test_mode_gate_from_combined_tools(access_config):
    cfg = _cfg(access_config)
    d = policy.decide("identity_get", mode="chat", principal=access.OWNER_LOCAL,
                      config=cfg, mode_tools=[])
    assert not d.allowed and d.gate == "mode"


def test_unknown_role_denied(access_config):
    cfg = _cfg(access_config)
    d = policy.decide("identity_get", mode="chat", principal=_p("x", "ghost", "desktop"), config=cfg)
    assert not d.allowed and d.gate == "role"


def test_taint_gate(access_config):
    cfg = _cfg(access_config)
    d = policy.decide("identity_get", mode="chat", principal=access.OWNER_LOCAL,
                      config=cfg, tainted=True)
    assert not d.allowed and d.gate == "taint"


def test_taint_blocks_every_tool_on_a_tainted_turn(access_config):
    # M4: a tainted turn may not commit through any tool; every one is gated.
    cfg = _cfg(access_config)
    allowed, blocked = policy.filter_tools(
        ["identity_get", "master_get", "jira_create"], mode="chat",
        principal=access.OWNER_LOCAL, config=cfg, tainted=True)
    assert allowed == []
    assert [name for name, _ in blocked] == ["identity_get", "master_get", "jira_create"]
    assert all(d.gate == "taint" for _, d in blocked)


def test_group_expansion(access_config):
    cfg = _cfg(access_config)
    assert policy.expand(("@read_only",), cfg.groups) == list(cfg.groups["read_only"])
    assert policy.expand(("plain_*",), cfg.groups) == ["plain_*"]


def test_filter_tools(access_config):
    cfg = _cfg(access_config)
    friend = _p("tg-1", "friend", "telegram")
    allowed, blocked = policy.filter_tools(
        ["identity_get", "master_get", "jira_create"],
        mode="chat", principal=friend, config=cfg)
    assert allowed == ["identity_get"]
    assert [name for name, _ in blocked] == ["master_get", "jira_create"]
    assert all(d.gate == "role" for _, d in blocked)


# --- web tools for non-owner chat roles (the "@internet" group) -------------

def _decide(tool, role, cfg):
    return policy.decide(tool, mode="chat",
                         principal=_p(role, role, "telegram"), config=cfg)


def test_family_and_partner_get_the_internet_tools(access_config):
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        assert _decide("exa_search", role, cfg).allowed
        assert _decide("exa_fetch", role, cfg).allowed


def test_internet_tools_require_the_allow(access_config):
    # A role with neither "@internet" nor a "*_search" wildcard is gated:
    # the group grants web access, so removing it revokes it.
    cfg = _cfg(access_config)
    for tool in ("exa_search", "exa_fetch"):
        d = _decide(tool, "guest", cfg)
        assert not d.allowed and d.gate == "role", tool
    # "friend" has "@read_only" (which this sample defines with "*_search") but
    # not "@internet", so fetch is still gated.
    assert not _decide("exa_fetch", "friend", cfg).allowed


def test_internet_tools_do_not_open_owner_files(access_config):
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        for tool in ("master_get", "master_set",
                     "relationship_get", "relationship_set"):
            d = _decide(tool, role, cfg)
            assert not d.allowed and d.gate == "role", (role, tool)


def test_internet_tools_filter_end_to_end(access_config):
    cfg = _cfg(access_config)
    tools = ["contacts_search", "identity_get", "exa_search", "exa_fetch",
             "master_get", "relationship_get"]
    for role in ("family", "partner"):
        allowed, blocked = policy.filter_tools(
            tools, mode="chat", principal=_p(role, role, "telegram"), config=cfg)
        assert "exa_search" in allowed and "exa_fetch" in allowed
        assert set(allowed) == {"contacts_search", "identity_get",
                                "exa_search", "exa_fetch"}
        assert {name for name, _ in blocked} == {"master_get", "relationship_get"}


# --- skills / meta / media / working-memory groups (@skills, @meta, ...) ----

ASSISTANT_TOOLS = [
    # skills
    "skill_read", "skill_add", "skill_used", "skill_suggest", "skill_stats",
    # meta (self-inspection)
    "list_all_tools", "list_all_skills",
    # media
    "media",
    # working memory + pinned context
    "working_add", "working_get", "working_update", "working_done",
    "working_clear", "context_pin", "context_status",
    "working_memory_add", "working_memory_get", "working_memory_clear",
]


def test_family_and_partner_get_skills_meta_media_and_working(access_config):
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        for tool in ASSISTANT_TOOLS:
            assert _decide(tool, role, cfg).allowed, (role, tool)


def test_assistant_groups_require_the_allow(access_config):
    # guest has only identity_get: none of the assistant tools are granted,
    # so the groups are what carry the access.
    cfg = _cfg(access_config)
    for tool in ("skill_read", "list_all_tools", "media", "working_add"):
        d = _decide(tool, "guest", cfg)
        assert not d.allowed and d.gate == "role", tool


def test_assistant_tools_do_not_open_power_or_owner_files(access_config):
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        for tool in ("master_set", "relationship_set", "email",
                     "identity_add"):
            d = _decide(tool, role, cfg)
            assert not d.allowed and d.gate == "role", (role, tool)


def test_family_and_partner_can_run_shell(access_config):
    # exec is a deliberate grant to family/partner (Bryan, Tasha); like the
    # other groups, removing it from the role's allow revokes it.
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        assert _decide("exec", role, cfg).allowed, role


# --- long-term memory writes (@memory_write) --------------------------------

def test_family_and_partner_can_write_long_term_memory(access_config):
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        for tool in ("memory_add", "remember"):
            assert _decide(tool, role, cfg).allowed, (role, tool)


def test_memory_write_group_does_not_grant_other_memory_tools(access_config):
    # forget / memory_update / the inbox stay gated; the group is narrow.
    cfg = _cfg(access_config)
    for role in ("family", "partner"):
        for tool in ("forget", "memory_update", "memory_inbox_list",
                     "memory_inbox_resolve"):
            d = _decide(tool, role, cfg)
            assert not d.allowed and d.gate == "role", (role, tool)

