"""Shared pytest fixtures.

Phase 0 (decision C11): the first tests in the repo to use pytest. Any test
that touches Freeda state must point ``FREEDA_HOME`` at a temp directory via
the ``freeda_home`` fixture, so the real ``~/.freeda`` is never read or written.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def freeda_home(tmp_path, monkeypatch):
    """A throwaway ``FREEDA_HOME`` for the duration of one test."""
    home = tmp_path / "freeda-home"
    monkeypatch.setenv("FREEDA_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def _reset_module_state():
    """Process-local caches must not leak between tests.

    ``retrieve`` remembers the last block it showed (so a correction can target
    it) and ``working`` remembers the last block it injected; both are keyed by
    ``(principal, session)`` and would otherwise carry over across tests.
    """
    def reset() -> None:
        try:
            from freeda_core import retrieve, working

            retrieve.clear_last_shown()
            working.reset_injection_state()
        except Exception:  # noqa: BLE001 - a missing module is not a failure
            pass

    reset()
    yield
    reset()


@pytest.fixture
def access_config(freeda_home):
    """Write ``config/access.toml`` under the temp home and bust the cache."""
    from freeda_core import access

    def write(text: str) -> Path:
        path = freeda_home / "config" / "access.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        access.clear_cache()
        return path

    return write


@pytest.fixture
def isolated_transcripts(tmp_path, monkeypatch):
    """Point ``freeda_sessions`` and ``code_backend`` at throwaway dirs.

    Phase 4's archive ingests from both, so a test that touches recall must
    never let those modules read the real ``~/.pyclaw`` or ``~/.freeda``.
    """
    import code_backend
    import freeda_sessions

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(freeda_sessions, "session_dir", lambda: sessions)
    monkeypatch.setattr(freeda_sessions, "INDEX_PATH", tmp_path / "sessions.json")

    home = tmp_path / "code"
    (home / "conversations").mkdir(parents=True)
    locks = home / "locks"
    monkeypatch.setattr(code_backend, "SESSIONS", home / "code_sessions.json")
    monkeypatch.setattr(code_backend, "CONVERSATION_DIR", home / "conversations")
    monkeypatch.setattr(code_backend, "SETTINGS", home / "code_backend.json")
    monkeypatch.setattr(code_backend, "LEGACY_COPILOT_SESSIONS",
                        home / "copilot_sessions.json")
    monkeypatch.setattr(code_backend, "LOCK_DIR", locks)
    monkeypatch.setattr(code_backend, "_settings_lock",
                        code_backend._SharedLock(locks / "code_backend.lock"))
    monkeypatch.setattr(code_backend, "_sessions_lock",
                        code_backend._SharedLock(locks / "code_sessions.lock"))
    monkeypatch.setattr(code_backend, "_sessions_cache", None)
    monkeypatch.setattr(code_backend, "_sessions_sig", None)

    # M3 retrieval reads the skill catalog; keep it off the real ~/.pyclaw.
    import skill_tools

    skills = tmp_path / "skills"
    skills.mkdir()
    monkeypatch.setattr(skill_tools, "GLOBAL_SKILLS", skills / "freeda_skills.md")
    monkeypatch.setattr(skill_tools, "LOCK_FILE", skills / ".skills.lock")
    monkeypatch.setattr(skill_tools, "HISTORY",
                        skills / "freeda_skill_history.jsonl")
    monkeypatch.setattr(skill_tools, "project_root", lambda: home)
    (home / ".freeda").mkdir(parents=True, exist_ok=True)
    return {"sessions": sessions, "code": home, "skills": skills}
