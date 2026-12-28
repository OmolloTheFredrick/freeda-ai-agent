"""W12 offline: classifications ordinal, access review quarterly, degraded never down."""
from datetime import date, timedelta

import pytest
from freeda_core.ihsan_personas.security_rules import (
    AccessGrant, ConnectionHealth, SecurityError, may_read, system_status,
)

TODAY = date(2026, 1, 19)


def test_the_four_labels_are_ordinal():
    assert may_read("restricted", "public") is True
    assert may_read("confidential", "confidential") is True
    assert may_read("internal", "restricted") is False
    assert may_read("public", "internal") is False


def test_unknown_labels_raise():
    with pytest.raises(SecurityError):
        may_read("secret", "public")


def test_quarterly_review_cadence():
    grant = AccessGrant("amina", "board-member", granted_on=TODAY - timedelta(days=100),
                        last_reviewed=TODAY - timedelta(days=91))
    assert grant.review_overdue(TODAY) is True
    recent = AccessGrant("amina", "board-member", granted_on=TODAY - timedelta(days=100),
                         last_reviewed=TODAY - timedelta(days=89))
    assert recent.review_overdue(TODAY) is False


def test_access_ends_the_same_day_the_role_ends():
    ended = AccessGrant("leaver", "consultant", granted_on=TODAY - timedelta(days=30),
                        last_reviewed=TODAY - timedelta(days=10), role_ended=TODAY)
    assert ended.must_be_removed(TODAY) is True
    tomorrow = AccessGrant("leaver", "consultant", granted_on=TODAY, last_reviewed=TODAY,
                           role_ended=TODAY - timedelta(days=1))
    assert tomorrow.removal_overdue(TODAY) is True
    active = AccessGrant("stayer", "consultant", granted_on=TODAY, last_reviewed=TODAY)
    assert active.must_be_removed(TODAY) is False


def test_one_dead_connection_degrades_never_stops():
    connections = [
        ConnectionHealth("outlook", up=True, degraded_capability="—"),
        ConnectionHealth("sharepoint", up=False,
                         degraded_capability="files read from local cache; filing queues"),
    ]
    status = system_status(connections)
    assert status["state"] == "degraded"
    assert status["usable"] is True
    assert status["degraded_connections"] == ["sharepoint"]
    capability = [c for c in status["connections"] if c["name"] == "sharepoint"][0]["capability"]
    assert "filing queues" in capability   # there is always an answer to what still works


def test_all_up_is_full():
    status = system_status([ConnectionHealth("outlook", True, "—")])
    assert status["state"] == "full"


def test_every_connection_declares_a_degraded_capability():
    # the field is mandatory — constructing without it is impossible
    with pytest.raises(TypeError):
        ConnectionHealth("erp", True)   # missing degraded_capability
