"""The OpenCode adapter rotates a too-large stored session before replaying it.

Incident 006: an OpenCode session outgrew TokenHarbor's 4 MB request cap. The
recovery branch retried in a fresh session, but only *after* OpenCode spent
minutes compacting and the provider rejected the replay. These tests pin the
pre-emptive half: a session the provider already rejected is remembered and
never replayed, and a session already near the cap is rotated before it is sent.

The adapter is driven through a scripted ``opencode`` so no live backend runs.
The fake records its argv and answers a resumed session with that same id and a
fresh one with ``ses_fresh``, so a test can assert which session was used.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import types
from pathlib import Path

import pytest

from freeda_app.runtime import code_backend
from freeda_app.runtime import local_qwen_client as lqc
from freeda_core import coding_agents

TOO_LARGE = ("AI.Error.InvalidRequest: This request is larger than 4 MB, the most "
             "a free account can send.")


def _provider(name: str = "opencode", model: str = "test/model"):
    return types.SimpleNamespace(name=name, model=model, api_key="",
                                 base_url="opencode" if name == "opencode" else "")


def _install_fake(tmp_path: Path, monkeypatch, *, fail_session: str = "") -> Path:
    """Install a fake ``opencode`` that records argv and echoes the session.

    A call carrying ``--session <id>`` answers with that id and ``resumed``;
    a call without one answers with ``ses_fresh`` and ``recovered``. When
    ``fail_session`` matches the id, it emits the provider's too-large error
    instead. Returns the file the argv lines are appended to.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "opencode"
    args_file = tmp_path / "opencode-args.txt"
    args_file.write_text("", encoding="utf-8")
    script.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_ARGS_FILE"\n'
        'session=""\n'
        'prev=""\n'
        'for a in "$@"; do\n'
        '  case "$a" in --session=*) session="${a#--session=}" ;; esac\n'
        '  if [ "$prev" = "--session" ]; then session="$a"; fi\n'
        '  prev="$a"\n'
        "done\n"
        'if [ -n "$FAIL_SESSION" ] && [ "$session" = "$FAIL_SESSION" ]; then\n'
        "  printf '%s\\n' '{\"type\":\"error\",\"error\":{\"type\":\"provider\","
        '"message":"' + TOO_LARGE + '"}}\'\n'
        "  exit 0\n"
        "fi\n"
        'if [ -n "$session" ]; then\n'
        "  printf '{\"type\":\"session\",\"sessionID\":\"%s\"}\\n' \"$session\"\n"
        "  printf '%s\\n' '{\"type\":\"text\",\"part\":{\"id\":\"t1\",\"text\":\"resumed\"}}'\n"
        "else\n"
        "  printf '%s\\n' '{\"type\":\"session\",\"sessionID\":\"ses_fresh\"}'\n"
        "  printf '%s\\n' '{\"type\":\"text\",\"part\":{\"id\":\"t1\",\"text\":\"recovered\"}}'\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("FAKE_ARGS_FILE", str(args_file))
    monkeypatch.setenv("FAIL_SESSION", fail_session)
    fa = lqc._agent()
    monkeypatch.setattr(fa, "OPENCODE_PERMISSIONS", "auto")
    monkeypatch.setattr(fa, "OPENCODE_AUTO", True)
    return args_file


def _run(client, seen: list) -> object:
    adapter = coding_agents.adapter_for("opencode", client)
    task = coding_agents.CodeTask(
        messages=[{"role": "user", "content": "do the thing"}],
        use_tools=True, provider=_provider(), host=client,
        on_event=lambda k, p: seen.append((k, p)))
    return asyncio.run(adapter.run(task))


def _setup(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(code_backend, "backend", lambda: "opencode")
    monkeypatch.setattr(code_backend, "folder", lambda: str(project))
    client = lqc.LocalLMClient()
    return client, client._code_conversation(), str(project)


# --------------------------------------------------------------------------- rotation


def test_a_rejected_session_is_never_replayed_again(tmp_path, monkeypatch,
                                                   freeda_home, isolated_transcripts):
    client, conv, project = _setup(tmp_path, monkeypatch)
    args_file = _install_fake(tmp_path, monkeypatch)
    monkeypatch.setattr(code_backend, "native_session_bytes", lambda *a: -1)
    code_backend.link_session(conv, "opencode", "ses_big", project)
    code_backend.mark_oversized(conv, "opencode", "ses_big")

    seen: list = []
    result = _run(client, seen)

    assert result.payload["id"] == "ses_fresh"
    assert code_backend.session_for(conv, "opencode", project) == "ses_fresh"
    calls = args_file.read_text(encoding="utf-8").splitlines()
    assert calls and all("ses_big" not in c for c in calls), calls
    notices = [p for k, p in seen if k == "notice"]
    assert any("too large" in str(n.get("label", "")).lower() for n in notices), notices


def test_a_session_over_the_byte_limit_rotates_before_sending(tmp_path, monkeypatch,
                                                              freeda_home,
                                                              isolated_transcripts):
    client, conv, project = _setup(tmp_path, monkeypatch)
    args_file = _install_fake(tmp_path, monkeypatch)
    monkeypatch.setattr(code_backend, "native_session_bytes",
                        lambda backend, sid: lqc.OPENCODE_SESSION_MAX_BYTES + 1)
    code_backend.link_session(conv, "opencode", "ses_big", project)

    seen: list = []
    result = _run(client, seen)

    assert result.payload["id"] == "ses_fresh"
    calls = args_file.read_text(encoding="utf-8").splitlines()
    assert calls and all("ses_big" not in c for c in calls), calls
    assert any("too large" in str(p.get("label", "")).lower()
               for k, p in seen if k == "notice")


def test_a_small_session_resumes_without_rotating(tmp_path, monkeypatch,
                                                  freeda_home, isolated_transcripts):
    client, conv, project = _setup(tmp_path, monkeypatch)
    args_file = _install_fake(tmp_path, monkeypatch)
    monkeypatch.setattr(code_backend, "native_session_bytes", lambda *a: 1000)
    code_backend.link_session(conv, "opencode", "ses_small", project)

    seen: list = []
    result = _run(client, seen)

    assert result.payload["id"] == "ses_small"
    assert code_backend.session_for(conv, "opencode", project) == "ses_small"
    calls = args_file.read_text(encoding="utf-8").splitlines()
    assert any("--session" in c and "ses_small" in c for c in calls), calls
    assert not [p for k, p in seen if k == "notice"
                and "too large" in str(p.get("label", "")).lower()]


def test_the_byte_guard_can_be_disabled(tmp_path, monkeypatch, freeda_home,
                                        isolated_transcripts):
    client, conv, project = _setup(tmp_path, monkeypatch)
    _install_fake(tmp_path, monkeypatch)
    monkeypatch.setattr(lqc, "OPENCODE_SESSION_MAX_BYTES", 0)
    consulted: list = []
    monkeypatch.setattr(code_backend, "native_session_bytes",
                        lambda *a: consulted.append(a) or 10 ** 9)
    code_backend.link_session(conv, "opencode", "ses_small", project)

    result = _run(client, [])

    assert result.payload["id"] == "ses_small"
    assert consulted == [], "the guard must not measure when disabled"


# --------------------------------------------------------------------------- remember a 413


def test_a_413_is_remembered_and_the_next_turn_rotates(tmp_path, monkeypatch,
                                                       freeda_home, isolated_transcripts):
    client, conv, project = _setup(tmp_path, monkeypatch)
    args_file = _install_fake(tmp_path, monkeypatch, fail_session="ses_big")
    monkeypatch.setattr(code_backend, "native_session_bytes", lambda *a: -1)
    code_backend.link_session(conv, "opencode", "ses_big", project)

    first = _run(client, [])
    assert first.payload["id"] == "ses_fresh"
    assert code_backend.is_oversized(conv, "opencode", "ses_big") is True

    # The owner points the conversation back at the rejected session. The next
    # turn must rotate on the remembered flag without ever sending it.
    code_backend.set_backend_session(conv, "opencode", "ses_big", project)
    args_file.write_text("", encoding="utf-8")
    second = _run(client, [])

    assert second.payload["id"] == "ses_fresh"
    calls = args_file.read_text(encoding="utf-8").splitlines()
    assert calls and all("ses_big" not in c for c in calls), calls


def test_oversized_ids_are_bounded(freeda_home, isolated_transcripts):
    conv = code_backend._conversation_id("conv-oversized-bounded")
    for i in range(7):
        code_backend.mark_oversized(conv, "opencode", f"ses_{i}")
    slot = code_backend._load_sessions()[conv]["backends"]["opencode"]
    assert len(slot["oversized"]) == 5
    assert code_backend.is_oversized(conv, "opencode", "ses_6") is True
    assert code_backend.is_oversized(conv, "opencode", "ses_0") is False


# --------------------------------------------------------------------------- the size reader


def test_native_session_bytes_reads_the_opencode_store(tmp_path, monkeypatch):
    db = tmp_path / "opencode.db"
    con = sqlite3.connect(db)
    con.execute("create table session_message (session_id text, data text)")
    con.execute("insert into session_message values ('ses_a', 'hello')")
    con.execute("insert into session_message values ('ses_a', 'world!')")
    con.execute("insert into session_message values ('ses_b', 'x')")
    con.commit()
    con.close()
    monkeypatch.setenv("FREEDA_OPENCODE_DB", str(db))

    assert code_backend.native_session_bytes("opencode", "ses_a") == 11
    assert code_backend.native_session_bytes("opencode", "ses_missing") == 0
    assert code_backend.native_session_bytes("codex", "ses_a") == -1


def test_native_session_bytes_unknown_returns_minus_one(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_OPENCODE_DB", str(tmp_path / "nope.db"))
    assert code_backend.native_session_bytes("opencode", "ses_a") == -1