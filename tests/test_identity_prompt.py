"""Identity in the prompt, and the deterministic "who am I" reply.

Covers the fix for the bridge's weak free model ignoring the end-of-prompt
identity note: the block now leads the system prompt, and a bare identity
question is answered from the resolved principal instead of from memory.
"""
from __future__ import annotations

from dataclasses import replace

from freeda_app.bridges import mobile_bridge as mb
from freeda_core import access
from freeda_app.runtime.local_qwen_client import _identity_block


def _principal(**kw):
    base = replace(access.OWNER_LOCAL, surface="telegram", auth="telegram")
    return replace(base, **kw)


OWNER = _principal(id="owner", name="Fred", role="owner")
FRIEND = _principal(id="friend-1", name="Bryan", role="friend")
FAMILY = _principal(id="bryan", name="Bryan", role="family")
PARTNER = _principal(id="tasha", name="Tasha", role="partner")


def test_identity_block_skips_the_local_owner():
    # The owner at their own desk (auth="local") needs no note.
    assert _identity_block(access.OWNER_LOCAL) == ""


def test_identity_block_leads_with_the_owner():
    block = _identity_block(OWNER)
    assert block.startswith("## Who I am talking to (authoritative)")
    assert "Fred, my owner" in block
    assert "on Telegram" in block


def test_owner_is_addressed_as_sir():
    # The owner asked to be called "sir" on Telegram in every reply, not merely
    # to have the prompt mention it as a fact. Both the leading block and the
    # end-of-prompt note must give the imperative and say not to use his name.
    for text in (_identity_block(OWNER), mb._principal_note(OWNER)):
        assert 'address him as "sir" in every reply' in text
        assert 'not his name' in text


def test_identity_block_warns_a_friend_off_owner_memory():
    block = _identity_block(FRIEND)
    assert "Bryan (role: friend)" in block
    assert "reveal owner-scoped memory" in block


def test_identity_block_guards_the_partner_from_family():
    # Family (Bryan) must be told the partner's private life is off limits,
    # whatever tool is later added, so this cannot silently regress.
    block = _identity_block(FAMILY)
    assert "Tasha" in block
    assert "off limits" in block
    assert "That's private to Tasha." in block
    assert "reveal owner-scoped memory" in block


def test_principal_note_guards_the_partner_from_family():
    note = mb._principal_note(FAMILY)
    assert "Tasha" in note
    assert "off limits" in note
    assert "That's private to Tasha." in note


def test_family_is_told_their_own_information_is_their_own():
    # Bryan may ask what Freeda knows about him or his contacts and get an
    # answer; the positive instruction must survive next to the Tasha boundary.
    for text in (_identity_block(FAMILY), mb._principal_note(FAMILY)):
        assert "is theirs" in text
        assert "answer plainly" in text
        assert "That's private to Tasha." in text


def test_identity_reply_is_exact_for_the_owner():
    assert mb._identity_reply(OWNER, "who am I?") == (
        "You're Fred — the owner, here on Telegram.")


def test_identity_reply_handles_common_phrasings():
    for text in ("Who is this?", "do you know who I am", "who's texting?",
                 "who am I talking to"):
        assert mb._identity_reply(FRIEND, text) == (
            "You're Bryan (friend), here on Telegram."), text


def test_identity_reply_lets_longer_requests_reach_the_model():
    assert mb._identity_reply(OWNER, "who am I and how do I deploy?") is None
    assert mb._identity_reply(None, "who am I?") is None


def test_status_rides_the_prompt_for_named_roles(freeda_home):
    # The owner sets one line; partner and family see it in their prompt so they
    # can ask "what's Fred doing?" without touching his memory.
    from freeda_core import status

    status.set_status(access.OWNER_LOCAL, "going to bed", ttl_minutes=60)
    for principal in (PARTNER, FAMILY):
        block = _identity_block(principal)
        assert "going to bed" in block
        assert "Fred's status" in block


def test_status_is_not_shown_to_a_friend(freeda_home):
    from freeda_core import status

    status.set_status(access.OWNER_LOCAL, "going to bed", ttl_minutes=60)
    assert "going to bed" not in _identity_block(FRIEND)


def test_status_block_is_empty_for_the_local_owner(freeda_home):
    # No status at all: the injection must not add stray text, and the local
    # owner's own prompt stays untouched regardless.
    assert "Fred's status" not in _identity_block(PARTNER)
    assert _identity_block(access.OWNER_LOCAL) == ""