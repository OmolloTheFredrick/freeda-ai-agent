"""Phase 3: session model, back-fill and visibility.

Every test stays on a throwaway ``FREEDA_HOME``/session directory: the real
``~/.freeda`` and ``~/.pyclaw`` are never read or written.
"""
from __future__ import annotations

import json
import time

import pytest

from freeda_core import access, session_model


# --------------------------------------------------------------------------- helpers

def _write_transcript(directory, name, session_id, prompt="hello", reply="ok"):
    """A minimal PyClaw v3 journal: a session header plus one turn."""
    path = directory / name
    rows = [
        {"type": "session", "id": session_id},
        {"type": "message", "message": {"role": "user", "content": prompt}},
        {"type": "message", "message": {"role": "assistant", "content": reply}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    """Point ``freeda_sessions`` at a temp transcript dir and index."""
    from freeda_app.runtime import freeda_sessions

    directory = tmp_path / "sessions"
    directory.mkdir()
    monkeypatch.setattr(freeda_sessions, "session_dir", lambda: directory)
    monkeypatch.setattr(freeda_sessions, "INDEX_PATH", tmp_path / "sessions.json")
    return directory


# --------------------------------------------------------------------------- model unit

def test_classify_name_marks_internal_runs():
    assert session_model.classify_name("freeda-widget.jsonl") == (
        session_model.KIND_INTERNAL, session_model.VISIBILITY_HIDDEN)
    assert session_model.classify_name("freeda-openrouter.jsonl") == (
        session_model.KIND_CHAT, session_model.VISIBILITY_WORKSPACE)


def test_visibility_defaults_and_filter():
    chat = {"kind": "chat"}
    internal = {"kind": "internal"}
    assert session_model.visibility_of(chat) == session_model.VISIBILITY_WORKSPACE
    assert session_model.visibility_of(internal) == session_model.VISIBILITY_HIDDEN
    assert session_model.is_hidden(internal) is True
    assert session_model.visible_to(chat, "owner") is True
    assert session_model.visible_to({"kind": "chat", "principal": "owner"}, "guest") is False
    assert session_model.visible_to({"kind": "chat", "visibility": "hidden"}, "owner") is False


def test_ensure_entry_is_idempotent():
    record: dict = {"title": "Hi", "updated": 1.0}
    assert session_model.ensure_entry("sid1", record, name="freeda-openrouter.jsonl") is True
    assert record["kind"] == "chat"
    assert record["visibility"] == "workspace"
    assert record["principal"] == "owner"
    assert record["segments"] == ["freeda-openrouter.jsonl"]
    assert record["active_segment"] == "freeda-openrouter.jsonl"
    assert record["compactions"] == []
    assert record["summary"] == ""
    assert session_model.ensure_entry("sid1", record,
                                      name="freeda-openrouter.jsonl") is False


def test_ensure_entry_project_fields():
    record: dict = {}
    session_model.ensure_entry("c-1-abc", record, name="c-1-abc.jsonl",
                               kind=session_model.KIND_PROJECT, project="/proj")
    assert record["kind"] == "project"
    assert record["project"] == "/proj"
    assert record["visibility"] == "workspace"


def test_segment_name_sanitises():
    assert session_model.segment_name("c-12-abc") == "c-12-abc.jsonl"
    assert "/" not in session_model.segment_name("resume:/a/b")
    assert ":" not in session_model.segment_name("resume:/a/b")


# --------------------------------------------------------------------------- back-fill

def test_first_load_backfills_fields_without_rewriting_transcripts(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    first = _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa1111bbbb")
    second = _write_transcript(sessions, "freeda-mlx.jsonl", "cccc2222dddd")
    before = {p.name: p.read_bytes() for p in (first, second)}

    freeda_sessions.list_sessions()

    # Index written, transcripts byte-for-byte unchanged.
    assert {p.name: p.read_bytes() for p in (first, second)} == before
    index = json.loads(freeda_sessions.INDEX_PATH.read_text())
    for sid in ("aaaa1111bbbb", "cccc2222dddd"):
        entry = index[sid]
        assert entry["kind"] == "chat"
        assert entry["principal"] == "owner"
        assert entry["visibility"] in ("workspace", "hidden")
        for field in session_model.MODEL_FIELDS:
            assert field in entry


def test_prompt_store_backfills_only_injection_text_present_in_legacy_prompt(tmp_path, monkeypatch):
    from freeda_app.runtime import prompt_store

    monkeypatch.setattr(prompt_store, "STORE_DIR", tmp_path / "prompts")
    raw = ("Please summarize this.\n\n[Relevant memory]\n"
           "The project uses Python.\n\n[Working memory]\nKeep the answer concise.")

    detail = prompt_store.backfill_legacy("legacy-session", "message-1", raw)

    assert detail["system_prompt"] == ""
    assert "was not saved" in detail["system_note"]
    assert detail["injected_prompt"] == (
        "[Relevant memory]\nThe project uses Python.\n\n"
        "[Working memory]\nKeep the answer concise.")
    assert prompt_store.load("legacy-session")["message-1"] == detail


def test_prompt_store_does_not_claim_missing_legacy_injection_was_absent(tmp_path, monkeypatch):
    from freeda_app.runtime import prompt_store

    monkeypatch.setattr(prompt_store, "STORE_DIR", tmp_path / "prompts")
    detail = prompt_store.backfill_legacy("legacy-session", "message-2", "hello")

    assert detail["injected_prompt"] == ""
    assert "No injection record" in detail["injected_note"]


def test_workspace_lists_exactly_one_chat(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    for i, sid in enumerate(("aaaa", "bbbb", "cccc")):
        _write_transcript(sessions, f"freeda-p{i}.jsonl", sid, prompt=f"q{i}")

    rows = freeda_sessions.list_sessions()
    assert len(rows) == 1
    assert rows[0]["kind"] == "chat"
    assert rows[0]["visibility"] == "workspace"
    # The other chats still exist, just hidden.
    assert len(freeda_sessions.list_sessions(include_hidden=True)) == 3


def test_visible_chat_follows_the_active_shared_chat(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    older = _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa")
    newer = _write_transcript(sessions, "freeda-mlx.jsonl", "bbbb")
    # The desktop publishes the older transcript as the one in use.
    freeda_home.mkdir(parents=True, exist_ok=True)
    (freeda_home / "shared_chat.json").write_text(json.dumps({"path": str(older)}))

    rows = freeda_sessions.list_sessions()
    assert len(rows) == 1
    assert rows[0]["name"] == older.name
    assert session_model.chat_session("owner") == "aaaa"


def test_newest_chat_becomes_the_single_row(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa")
    newer = _write_transcript(sessions, "freeda-mlx.jsonl", "bbbb")
    later = time.time() + 5
    import os

    os.utime(newer, (later, later))

    rows = freeda_sessions.list_sessions()
    assert rows[0]["name"] == newer.name
    assert session_model.chat_session("owner") == "bbbb"


# --------------------------------------------------------------------------- hidden / internal

def test_internal_sessions_are_never_listed(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa")
    _write_transcript(sessions, "freeda-widget.jsonl", "wwww", prompt="news summary")

    rows = freeda_sessions.list_sessions()
    assert [r["id"] for r in rows] == ["aaaa"]
    index = json.loads(freeda_sessions.INDEX_PATH.read_text())
    assert index["wwww"]["kind"] == "internal"
    assert index["wwww"]["visibility"] == "hidden"


def test_explicitly_hidden_chat_is_never_listed(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa")
    _write_transcript(sessions, "freeda-mlx.jsonl", "bbbb")
    index = {"bbbb": {"title": "Private", "updated": time.time(),
                      "kind": "chat", "visibility": "hidden",
                      "principal": "owner"}}
    freeda_sessions.INDEX_PATH.write_text(json.dumps(index))

    ids = [r["id"] for r in freeda_sessions.list_sessions()]
    assert "bbbb" not in ids
    assert "bbbb" in [r["id"] for r in freeda_sessions.list_sessions(include_hidden=True)]


# --------------------------------------------------------------------------- principal isolation

def test_second_principal_never_sees_owner_session(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa", prompt="owner secret")
    freeda_sessions.list_sessions()  # back-fill as owner

    assert len(freeda_sessions.list_sessions(principal="owner")) == 1
    assert freeda_sessions.list_sessions(principal="guest") == []

    guest = access.Principal(id="guest", name="Guest", kind="human",
                             role="guest", surface="telegram")
    with access.use(guest):
        assert freeda_sessions.list_sessions() == []
    with access.use(access.OWNER_LOCAL):
        assert len(freeda_sessions.list_sessions()) == 1


# --------------------------------------------------------------------------- deletion

def test_deleting_the_chat_promotes_the_next(freeda_home, sessions):
    from freeda_app.runtime import freeda_sessions

    older = _write_transcript(sessions, "freeda-openrouter.jsonl", "aaaa")
    newer = _write_transcript(sessions, "freeda-mlx.jsonl", "bbbb")
    later = time.time() + 5
    import os

    os.utime(newer, (later, later))
    assert freeda_sessions.list_sessions()[0]["name"] == newer.name

    assert freeda_sessions.delete_session(newer.name) is True
    rows = freeda_sessions.list_sessions()
    assert [r["name"] for r in rows] == [older.name]
    assert session_model.chat_session("owner") == "aaaa"


# --------------------------------------------------------------------------- project sessions

@pytest.fixture
def code_env(tmp_path, monkeypatch):
    """Isolate ``code_backend`` behind a temp registry, logs and locks."""
    from freeda_app.runtime import code_backend

    home = tmp_path / "code"
    (home / "conversations").mkdir(parents=True)
    locks = home / "locks"
    monkeypatch.setattr(code_backend, "SESSIONS", home / "code_sessions.json")
    monkeypatch.setattr(code_backend, "CONVERSATION_DIR", home / "conversations")
    monkeypatch.setattr(code_backend, "SETTINGS", home / "code_backend.json")
    monkeypatch.setattr(code_backend, "LEGACY_COPILOT_SESSIONS", home / "copilot_sessions.json")
    monkeypatch.setattr(code_backend, "LOCK_DIR", locks)
    monkeypatch.setattr(code_backend, "_settings_lock",
                        code_backend._SharedLock(locks / "code_backend.lock"))
    monkeypatch.setattr(code_backend, "_sessions_lock",
                        code_backend._SharedLock(locks / "code_sessions.lock"))
    monkeypatch.setattr(code_backend, "_sessions_cache", None)
    monkeypatch.setattr(code_backend, "_sessions_sig", None)
    return home


def _seed_conversation(home, conv, folder, ts, **extra):
    log = home / "conversations" / f"{conv}.jsonl"
    rows = [
        {"ts": ts, "backend": "opencode", "role": "user", "content": "do a thing"},
        {"ts": ts + 1, "backend": "opencode", "role": "assistant", "content": "done"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    path = home / "code_sessions.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[conv] = {"folder": folder, "backends": {}, "turns": 2,
                  "created": ts, **extra}
    path.write_text(json.dumps(data))


def test_project_conversations_backfill_and_filter(freeda_home, code_env):
    from freeda_app.runtime import code_backend

    folder = "/proj"
    _seed_conversation(code_env, "c-1-aaa", folder, ts=100.0)
    _seed_conversation(code_env, "c-2-bbb", folder, ts=200.0)
    _seed_conversation(code_env, "c-3-ccc", folder, ts=300.0,
                       kind="internal", visibility="hidden")

    rows = code_backend.conversations_in(folder)
    found = {r["conversation"] for r in rows}
    assert found == {"c-1-aaa", "c-2-bbb"}  # internal never listed
    assert rows[0]["conversation"] == "c-2-bbb"  # newest first

    index = json.loads((code_env / "code_sessions.json").read_text())
    assert index["c-1-aaa"]["kind"] == "project"
    assert index["c-1-aaa"]["project"] == folder
    assert index["c-1-aaa"]["segments"] == ["c-1-aaa.jsonl"]


def test_one_project_session_per_folder(freeda_home, code_env):
    from freeda_app.surfaces import workspace

    folder = "/proj"
    _seed_conversation(code_env, "c-1-aaa", folder, ts=100.0)
    _seed_conversation(code_env, "c-2-bbb", folder, ts=200.0)

    data = {"sessions": []}
    workspace.weave_code_conversations(data, folder)
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["id"] == workspace.CONV_PREFIX + "c-2-bbb"


def test_project_listing_prefers_the_active_conversation(freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend
    from freeda_app.surfaces import workspace

    folder = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()
    _seed_conversation(code_env, "c-1-aaa", folder, ts=100.0, title="Default Session")
    _seed_conversation(code_env, "c-2-bbb", folder, ts=200.0)
    code_backend.adopt_conversation("c-1-aaa", folder)

    data = {"sessions": []}
    workspace.weave_code_conversations(data, folder)
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["id"] == workspace.CONV_PREFIX + "c-1-aaa"
    assert data["sessions"][0]["title"] == "Default Session"


def test_project_conversation_title_prefers_the_stored_name(freeda_home, code_env):
    from freeda_app.runtime import code_backend
    from freeda_app.surfaces import workspace

    folder = "/proj"
    _seed_conversation(code_env, "c-1-aaa", folder, ts=100.0)

    # No stored title: the listing falls back to the first user prompt.
    data = {"sessions": []}
    workspace.weave_code_conversations(data, folder)
    assert data["sessions"][0]["title"] == "do a thing"

    assert code_backend.set_title("c-1-aaa", "  Default   Session ") == "Default Session"
    assert code_backend.record("c-1-aaa")["title"] == "Default Session"

    data = {"sessions": []}
    workspace.weave_code_conversations(data, folder)
    assert data["sessions"][0]["title"] == "Default Session"

    # Clearing the name falls back to the first prompt again.
    code_backend.set_title("c-1-aaa", "   ")
    data = {"sessions": []}
    workspace.weave_code_conversations(data, folder)
    assert data["sessions"][0]["title"] == "do a thing"


# --------------------------------------------------------------------------- adopt/resume

def test_adopting_an_unknown_session_joins_the_folder_conversation(
        freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    current = code_backend.conversation()

    conv, created = code_backend.adopt("opencode", "ses-stray", str(folder))

    assert created is False           # no new conversation was minted
    assert conv == current
    assert code_backend.conversation() == current
    assert code_backend.conversation_for("opencode", "ses-stray") == current


def test_adopting_an_unknown_session_without_a_folder_mints_one(
        freeda_home, code_env):
    from freeda_app.runtime import code_backend

    before = code_backend.conversation()
    conv, created = code_backend.adopt("opencode", "ses-stray", "")

    assert created is True
    assert conv != before
    assert code_backend.conversation_for("opencode", "ses-stray") == conv


def test_adopting_uses_the_remembered_conversation_of_another_folder(
        freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    code_backend.set_folder(str(a))
    conv_a = code_backend.conversation()
    code_backend.set_folder(str(b))
    conv_b = code_backend.conversation()
    code_backend.set_folder(str(a))
    assert code_backend.conversation() == conv_a

    conv, created = code_backend.adopt("opencode", "ses-stray", str(b))
    assert created is False
    assert conv == conv_b


def test_an_already_linked_session_keeps_its_conversation(
        freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    code_backend.set_folder(str(a))
    owner = code_backend.conversation()
    code_backend.link_session(owner, "opencode", "ses-known", str(a))
    code_backend.set_folder(str(b))

    conv, created = code_backend.adopt("opencode", "ses-known", str(b))
    assert conv == owner
    assert created is False


# --------------------------------------------------------------------------- pinning / prune

def test_set_backend_session_pins_and_resists_a_relink(freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()
    code_backend.link_session(conv, "opencode", "ses-old", str(folder))

    pinned = code_backend.set_backend_session(conv, "opencode", "ses-chosen", str(folder))

    assert pinned == "ses-chosen"
    assert code_backend.session_for(conv, "opencode") == "ses-chosen"
    assert "ses-chosen" in code_backend.session_ids_for(conv, "opencode")
    # An in-flight or stray turn reporting another id no longer moves the pointer.
    code_backend.link_session(conv, "opencode", "ses-stray", str(folder))
    code_backend.register_session(conv, "opencode", "ses-stray", str(folder))
    assert code_backend.session_for(conv, "opencode") == "ses-chosen"


def test_unpin_backend_session_allows_a_relink(freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()
    code_backend.set_backend_session(conv, "opencode", "ses-chosen", str(folder))

    assert code_backend.unpin_backend_session(conv, "opencode") is True
    assert code_backend.unpin_backend_session(conv, "opencode") is False

    code_backend.link_session(conv, "opencode", "ses-next", str(folder))
    assert code_backend.session_for(conv, "opencode") == "ses-next"


def test_unlink_session_drops_a_stray_and_returns_to_the_pin(freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()
    code_backend.link_session(conv, "opencode", "ses-stray", str(folder))
    code_backend.set_backend_session(conv, "opencode", "ses-keep", str(folder))
    # Reproduce the poisoning: drop the pin and let the pointer drift to the stray.
    code_backend.unpin_backend_session(conv, "opencode")
    code_backend.link_session(conv, "opencode", "ses-stray", str(folder))
    assert code_backend.session_for(conv, "opencode") == "ses-stray"

    assert code_backend.unlink_session(conv, "opencode", "ses-stray") is True
    assert "ses-stray" not in code_backend.session_ids_for(conv, "opencode")
    assert code_backend.session_for(conv, "opencode") == "ses-keep"
    assert code_backend.unlink_session(conv, "opencode", "ses-stray") is False


def test_the_first_link_pins_and_a_later_stray_cannot_move_the_pointer(
        freeda_home, code_env, tmp_path):
    """The first session a conversation gets is pinned, so it never drifts.

    This is the incident-001 guard: without it, the next reported id (a stray
    or an in-flight turn) silently took the conversation over.
    """
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()

    code_backend.link_session(conv, "opencode", "ses-first", str(folder))
    assert code_backend.session_for(conv, "opencode") == "ses-first"

    # A later, different id (a child or in-flight session) is ignored.
    code_backend.link_session(conv, "opencode", "ses-stray", str(folder))
    code_backend.register_session(conv, "opencode", "ses-stray", str(folder))
    assert code_backend.session_for(conv, "opencode") == "ses-first"
    assert "ses-stray" not in code_backend.session_ids_for(conv, "opencode")


def test_register_session_pins_on_its_first_link(freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()

    code_backend.register_session(conv, "opencode", "ses-live", str(folder))
    code_backend.link_session(conv, "opencode", "ses-other", str(folder))
    assert code_backend.session_for(conv, "opencode") == "ses-live"


def test_adopt_moves_the_pin_to_the_opened_session(freeda_home, code_env, tmp_path):
    """A deliberate open (``adopt``) moves the pin; a stray does not."""
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()
    code_backend.link_session(conv, "opencode", "ses-old", str(folder))

    adopted, created = code_backend.adopt("opencode", "ses-opened", str(folder))

    assert adopted == conv and created is False
    assert code_backend.session_for(conv, "opencode") == "ses-opened"
    assert "ses-opened" in code_backend.session_ids_for(conv, "opencode")


def test_prune_turns_removes_rows_backs_up_and_renumbers(freeda_home, code_env, tmp_path):
    from freeda_app.runtime import code_backend

    folder = tmp_path / "proj"
    folder.mkdir()
    code_backend.set_folder(str(folder))
    conv = code_backend.conversation()
    for i in range(6):
        code_backend.append_turn(conv, "opencode", "user", f"m{i}")
        code_backend.append_turn(conv, "opencode", "assistant", f"r{i}")
    assert len(code_backend.read_turns(conv)) == 12

    result = code_backend.prune_turns(conv, [0, 1, 11])

    assert result["removed"] == 3 and result["kept"] == 9
    assert result["backup"] and list((code_env / "conversations").glob("*.bak"))
    kept = [r["content"] for r in code_backend.read_turns(conv)]
    assert kept[:2] == ["m1", "r1"] and kept[-1] == "m5"
    assert code_backend.record(conv)["turns"] == 9


def test_mark_internal_hides_a_subagent_conversation(freeda_home, code_env):
    from freeda_app.runtime import code_backend
    from freeda_core import session_model

    conv = "code-task-abc"
    code_backend.mark_internal(conv)
    code_backend.append_turn(conv, "opencode", "user", "read only")
    code_backend.append_turn(conv, "opencode", "assistant", "report")

    assert code_backend.record(conv)["kind"] == session_model.KIND_INTERNAL
    assert session_model.is_hidden(code_backend.record(conv))
    # A known entry also stops ``--continue`` onto an unrelated native session.
    assert code_backend.may_continue_latest(conv) is False
