"""The owner's shared status line: storage, privacy, expiry and tools."""
from __future__ import annotations

import asyncio
import json
import stat

import pytest

from freeda_core import access, status


def _p(pid: str, role: str, surface: str = "telegram") -> access.Principal:
    return access.Principal(id=pid, name=pid.title(), kind="human",
                            role=role, surface=surface, auth="telegram")


OWNER = access.OWNER_LOCAL
PARTNER = _p("tasha", "partner")
FAMILY = _p("bryan", "family")
FRIEND = _p("friend-1", "friend")


def _text(result) -> str:
    return result.content[0]["text"]


def test_owner_sets_and_named_roles_read(freeda_home):
    status.set_status(OWNER, "going to bed", ttl_minutes=60, now=1000)
    assert status.for_role("partner", now=1001)["text"] == "going to bed"
    assert status.for_role("family", now=1001)["text"] == "going to bed"
    assert status.for_role("owner", now=1001)["text"] == "going to bed"


def test_a_role_not_named_cannot_read_it(freeda_home):
    status.set_status(OWNER, "going to bed", now=1000)
    assert status.for_role("friend", now=1000) is None
    assert status.for_role("guest", now=1000) is None


def test_only_the_owner_may_set_or_clear(freeda_home):
    with pytest.raises(PermissionError):
        status.set_status(PARTNER, "not mine")
    status.set_status(OWNER, "going to bed", now=1000)
    with pytest.raises(PermissionError):
        status.clear_status(FAMILY)
    assert status.current(now=1000)["text"] == "going to bed"


def test_status_expires(freeda_home):
    status.set_status(OWNER, "at work", ttl_minutes=1, now=1000)
    assert status.current(now=1059) is not None
    assert status.current(now=1060) is None


def test_zero_ttl_never_expires(freeda_home):
    status.set_status(OWNER, "flying, offline", ttl_minutes=0, now=1000)
    assert status.current(now=10**9)["text"] == "flying, offline"


def test_empty_text_clears(freeda_home):
    status.set_status(OWNER, "going to bed", now=1000)
    assert status.current(now=1000) is not None
    assert status.set_status(OWNER, "", now=1001) == {}
    assert status.current(now=1001) is None


def test_visible_to_can_be_narrowed(freeda_home):
    status.set_status(OWNER, "busy", visible_to=["partner"], now=1000)
    assert status.for_role("partner", now=1000) is not None
    assert status.for_role("family", now=1000) is None


def test_text_is_one_short_line(freeda_home):
    status.set_status(OWNER, "going   to\nbed", now=1000)
    assert status.current(now=1000)["text"] == "going to bed"
    status.set_status(OWNER, "x" * 400, now=1000)
    assert len(status.current(now=1000)["text"]) == status.MAX_CHARS


def test_the_file_is_private(freeda_home):
    status.set_status(OWNER, "going to bed", now=1000)
    path = status.status_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    data = json.loads(path.read_text())
    assert data["text"] == "going to bed"
    assert data["by"] == "owner"
    assert data["expires"] > data["updated"]


def test_block_names_the_status_and_is_scoped(freeda_home):
    status.set_status(OWNER, "going to bed", now=1000)
    block = status.block_for_role("partner", now=1060)
    assert "going to bed" in block
    assert "set 1 min ago" in block
    assert status.block_for_role("friend", now=1060) == ""


def test_tools_set_read_and_refuse_a_non_owner(freeda_home):
    from freeda_app.tools.status_tools import StatusGetTool, StatusSetTool

    with access.use(OWNER):
        out = _text(asyncio.run(StatusSetTool().execute("c", {"text": "going to bed"})))
        assert "status set" in out and "partner" in out

    with access.use(PARTNER):
        assert "going to bed" in _text(asyncio.run(StatusGetTool().execute("c", {})))
        denied = asyncio.run(StatusSetTool().execute("c", {"text": "hijack"}))
        assert denied.is_error

    with access.use(FRIEND):
        assert "no status is set" in _text(asyncio.run(StatusGetTool().execute("c", {})))


def test_tool_clear_empties_it(freeda_home):
    from freeda_app.tools.status_tools import StatusSetTool

    with access.use(OWNER):
        asyncio.run(StatusSetTool().execute("c", {"text": "going to bed"}))
        out = _text(asyncio.run(StatusSetTool().execute("c", {"text": ""})))
    assert "cleared" in out
    assert status.current() is None