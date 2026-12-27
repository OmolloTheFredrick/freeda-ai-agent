"""Per-principal session isolation.

A resolved non-owner principal (today, a Telegram family/partner) must get its
own PyClaw transcript, so one person's history never becomes another's context
and the desktop's shared chat is never followed or continued. The owner, local
turns and the phone keep the shared provider transcript.
"""
from __future__ import annotations

from dataclasses import replace

from freeda_app.runtime import local_qwen_client as lqc
from freeda_core import access


def _principal(**kw):
    base = replace(access.OWNER_LOCAL, surface="telegram", auth="telegram")
    return replace(base, **kw)


BRYAN = _principal(id="bryan", name="Bryan", role="family")
TASHA = _principal(id="tasha", name="Tasha", role="partner")
OWNER_TG = _principal(id="owner", name="Fred", role="owner")


def test_session_key_isolates_non_owner_principals():
    assert lqc._principal_session_key("openrouter", BRYAN) == "openrouter@bryan"
    assert lqc._principal_session_key("openrouter", TASHA) == "openrouter@tasha"


def test_session_key_keeps_owner_and_local_shared():
    # The owner's Telegram folds into the owner's shared transcript; a local
    # turn (desktop/phone) is unchanged; no principal is unchanged.
    assert lqc._principal_session_key("openrouter", OWNER_TG) == "openrouter"
    assert lqc._principal_session_key("openrouter", access.OWNER_LOCAL) == "openrouter"
    assert lqc._principal_session_key("openrouter", None) == "openrouter"


def test_two_principals_never_share_a_key():
    keys = {
        lqc._principal_session_key("openrouter", p)
        for p in (BRYAN, TASHA, OWNER_TG, access.OWNER_LOCAL)
    }
    # owner/local collide by design (shared); the two friends are distinct.
    assert "openrouter@bryan" in keys
    assert "openrouter@tasha" in keys
    assert keys != {"openrouter"}


class _FakeSession:
    def __init__(self, path):
        self.path = path

    def write_header(self):
        self.path.write_text('{"type": "session"}\n', encoding="utf-8")


class _FakeSessionManager:
    @staticmethod
    def open(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("", encoding="utf-8")
        return _FakeSession(path)


class _FakeAgent:
    SESSION_DIR = None  # set per test
    SessionManager = _FakeSessionManager


def _client(monkeypatch, tmp_path):
    lqc._agent  # noqa: B018 - ensure the module attribute exists
    fake = _FakeAgent()
    fake.SESSION_DIR = tmp_path
    monkeypatch.setattr(lqc, "_agent", lambda: fake)
    client = lqc.LocalLMClient()
    client._sessions = {}
    return client


def test_isolated_principal_detection(monkeypatch, freeda_home, tmp_path):
    client = _client(monkeypatch, tmp_path)
    client._turn_principal = BRYAN
    assert client._isolated_principal() is BRYAN
    client._turn_principal = OWNER_TG
    assert client._isolated_principal() is None
    client._turn_principal = access.OWNER_LOCAL
    assert client._isolated_principal() is None


def test_get_session_uses_principal_file(monkeypatch, freeda_home, tmp_path):
    client = _client(monkeypatch, tmp_path)
    # A desktop-follow key is set; an isolated turn must ignore it.
    client._live_key = "openrouter"
    client._turn_principal = BRYAN

    session = client._get_session("openrouter")

    bryan_file = tmp_path / "freeda-openrouter@bryan.jsonl"
    shared_file = tmp_path / "freeda-openrouter.jsonl"
    assert bryan_file.exists(), sorted(p.name for p in tmp_path.iterdir())
    assert not shared_file.exists()
    # Same principal reuses the cached session (no duplicate open).
    assert client._get_session("openrouter") is session


def test_two_principals_get_separate_files(monkeypatch, freeda_home, tmp_path):
    client = _client(monkeypatch, tmp_path)
    client._turn_principal = BRYAN
    client._get_session("openrouter")
    client._turn_principal = TASHA
    client._get_session("openrouter")
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["freeda-openrouter@bryan.jsonl", "freeda-openrouter@tasha.jsonl"]


def test_owner_keeps_the_shared_file(monkeypatch, freeda_home, tmp_path):
    client = _client(monkeypatch, tmp_path)
    client._turn_principal = access.OWNER_LOCAL
    client._get_session("openrouter")
    assert (tmp_path / "freeda-openrouter.jsonl").exists()


class _FakeProvider:
    name = "openrouter"


def test_active_session_path_follows_the_principal(monkeypatch, freeda_home, tmp_path):
    client = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(client, "_active_provider", lambda: _FakeProvider())
    monkeypatch.setattr(client, "_is_opencode", lambda prov: False)

    client._turn_principal = BRYAN
    assert client.active_session_path().endswith("freeda-openrouter@bryan.jsonl")

    client._turn_principal = access.OWNER_LOCAL
    assert client.active_session_path().endswith("freeda-openrouter.jsonl")


def test_active_session_path_isolates_before_resume(monkeypatch, freeda_home, tmp_path):
    # Even with a desktop resume pinned, an isolated turn reports its own file.
    client = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(client, "_active_provider", lambda: _FakeProvider())
    monkeypatch.setattr(client, "_is_opencode", lambda prov: False)
    shared = tmp_path / "freeda-openrouter.jsonl"
    shared.write_text("", encoding="utf-8")
    client._resumed = shared
    client._turn_principal = BRYAN
    assert client.active_session_path().endswith("freeda-openrouter@bryan.jsonl")


class _FakePlan:
    engine = "pyclaw"
    lean = False
    name = "chat"
    provider = "active"
    tools = True
    label = "Chat"


def test_isolated_turn_skips_the_desktop_shared_chat(monkeypatch, freeda_home, tmp_path):
    # The core guard: a friend/partner turn must not follow (sync) or publish
    # the desktop's shared chat, while the owner's turn still does.
    import asyncio

    client = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(lqc, "SHARED_CHAT_LOCK", tmp_path / "locks" / "chat_turn.lock")
    monkeypatch.setattr(client, "_resolve", lambda modes, use_tools=None, text="", tier=None: _FakePlan())
    calls = {"sync": 0, "publish": 0, "seen": 0}
    monkeypatch.setattr(client, "sync_shared_chat",
                        lambda: calls.__setitem__("sync", calls["sync"] + 1))
    monkeypatch.setattr(client, "publish_shared_chat",
                        lambda: calls.__setitem__("publish", calls["publish"] + 1))
    monkeypatch.setattr(client, "_mark_shared_seen",
                        lambda: calls.__setitem__("seen", calls["seen"] + 1))
    ran = []

    async def fake_run_chat(messages, max_tokens, modes, on_event,
                            ephemeral=False, use_tools=None, tier=None):
        ran.append(messages)
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(client, "_run_chat", fake_run_chat)
    msg = [{"role": "user", "content": "hi"}]

    client._turn_principal = BRYAN
    asyncio.run(client._guarded_body(msg, None, {"chat"}, None))
    assert len(ran) == 1
    assert calls == {"sync": 0, "publish": 0, "seen": 0}

    client._turn_principal = access.OWNER_LOCAL
    asyncio.run(client._guarded_body(msg, None, {"chat"}, None))
    assert calls == {"sync": 1, "publish": 1, "seen": 1}
