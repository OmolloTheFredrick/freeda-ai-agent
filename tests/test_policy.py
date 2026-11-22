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
