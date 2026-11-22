from __future__ import annotations

import pytest

from freeda_core import access

SAMPLE = """\
version = 1

[groups]
memory = ['master_*', 'identity_get', 'contacts_*', 'relationship_*', 'memory_*', 'session_*', 'recall_*']
read_only = ['*_get', '*_search', 'list_*', 'recall_*']
memory_write = ['memory_add', 'remember']
internet = ['exa_search', 'exa_fetch']
meta = ['list_all_tools', 'list_all_skills']
skills = ['skill_*']
working = ['working_*', 'context_*']
media = ['media']

[roles.owner]
modes = ['chat', 'plan', 'work', 'code']
allow = ['*']
deny = []
memory_scopes = ['owner', 'all']
approvals = 'self'

[roles.friend]
modes = ['chat']
allow = ['@read_only']
deny = ['master_*', 'contacts_*', 'relationship_*']
memory_scopes = ['all', 'role:friend']
approvals = 'owner'

[roles.family]
modes = ['chat']
allow = ['@read_only', 'contacts_*', '@internet', '@meta', '@skills', '@working', '@media', '@memory_write', 'exec']
deny = ['master_*', 'relationship_*']
memory_scopes = ['role:friend', 'role:family']
approvals = 'owner'

[roles.partner]
modes = ['chat']
allow = ['@read_only', 'contacts_*', '@internet', '@meta', '@skills', '@working', '@media', '@memory_write', 'exec']
deny = ['master_*', 'relationship_*']
memory_scopes = ['role:friend', 'role:partner']
approvals = 'owner'

[roles.guest]
modes = ['chat']
allow = ['identity_get']
deny = ['@memory']
memory_scopes = ['all']
approvals = 'none'

[[principals]]
id = 'owner'
name = 'Owner'
role = 'owner'
kind = 'human'
surfaces = ['desktop', 'terminal', 'workspace', 'orb', 'mini', 'phone', 'tv']

[[principals]]
id = 'tg-1'
name = 'Friend'
role = 'friend'
kind = 'human'
surfaces = ['telegram']

[surfaces.telegram.map]
'123456789' = 'tg-1'
"""


# --- compatibility mode (no access.toml) -----------------------------------

def test_no_config_is_none(freeda_home):
    assert access.load_config() is None


def test_local_surfaces_are_owner_without_config(freeda_home):
    for surface in ("desktop", "terminal", "workspace", "orb", "mini"):
        p = access.resolve_principal(surface)
        assert p.id == "owner" and p.role == "owner" and p.auth == "local"


def test_telegram_is_owner_without_config(freeda_home):
    p = access.resolve_principal("telegram", {"user_id": "9"})
    assert p.id == "owner" and p.auth == "telegram"


# --- sample config ----------------------------------------------------------

def test_load_sample_config(access_config):
    access_config(SAMPLE)
    cfg = access.load_config()
    assert cfg is not None
    assert set(cfg.roles) == {"owner", "friend", "family", "partner", "guest"}
    assert cfg.telegram_map == {"123456789": "tg-1"}


def test_local_resolves_to_owner_from_config(access_config):
    access_config(SAMPLE)
    cfg = access.load_config()
    p = access.resolve_principal("desktop", config=cfg)
    assert p.id == "owner" and p.surface == "desktop"


def test_phone_maps_to_owner_with_token_auth(access_config):
    access_config(SAMPLE)
    cfg = access.load_config()
    p = access.resolve_principal("phone", config=cfg)
    assert p.id == "owner" and p.auth == "token"


def test_telegram_map_hit_and_miss(access_config):
    access_config(SAMPLE)
    cfg = access.load_config()
    hit = access.resolve_principal("telegram", {"user_id": "123456789"}, config=cfg)
    assert hit.id == "tg-1" and hit.role == "friend" and hit.surface == "telegram"
    with pytest.raises(PermissionError):
        access.resolve_principal("telegram", {"user_id": "000"}, config=cfg)


def test_unknown_surface_is_rejected(freeda_home):
    with pytest.raises(PermissionError):
        access.resolve_principal("moon")


# --- validation -------------------------------------------------------------

def test_unknown_top_level_key_rejected(access_config):
    access_config("version = 1\nnonsense = true\n")
    with pytest.raises(access.AccessConfigError):
        access.load_config()


def test_wrong_version_rejected(access_config):
    access_config("version = 2\n")
    with pytest.raises(access.AccessConfigError):
        access.load_config()


def test_principal_with_unknown_role_rejected(access_config):
    access_config("version = 1\n[[principals]]\nid = 'x'\nrole = 'ghost'\n")
    with pytest.raises(access.AccessConfigError):
        access.load_config()


def test_duplicate_principal_id_rejected(access_config):
    access_config(
        "version = 1\n[roles.owner]\nallow = ['*']\n"
        "[[principals]]\nid = 'x'\nrole = 'owner'\n"
        "[[principals]]\nid = 'x'\nrole = 'owner'\n"
    )
    with pytest.raises(access.AccessConfigError):
        access.load_config()


def test_unknown_group_reference_rejected(access_config):
    access_config(
        "version = 1\n[roles.owner]\nallow = ['@nope']\n"
        "[[principals]]\nid = 'x'\nrole = 'owner'\n"
    )
    with pytest.raises(access.AccessConfigError):
        access.load_config()


# --- fail closed ------------------------------------------------------------

def test_current_raises_when_unset(freeda_home):
    with pytest.raises(access.NoPrincipal):
        access.current()


def test_use_sets_and_resets(freeda_home):
    with access.use(access.OWNER_LOCAL):
        assert access.current().id == "owner"
    with pytest.raises(access.NoPrincipal):
        access.current()


def test_effective_falls_back_to_owner(freeda_home):
    assert access.effective().id == "owner"


def test_surface_for_source():
    assert access.surface_for_source("mobile") == "phone"
    assert access.surface_for_source("mini") == "mini"
    assert access.surface_for_source("") == "desktop"
    assert access.surface_for_source("weird") == "desktop"
