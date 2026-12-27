"""Shared pytest fixtures.

Phase 0 (decision C11): the first tests in the repo to use pytest. Any test
that touches Freeda state must point ``FREEDA_HOME`` at a temp directory via
the ``freeda_home`` fixture, so the real ``~/.freeda`` is never read or written.

``FREEDA_HOME`` alone is not enough: several modules resolve their files from
``Path.home() / ".freeda"`` *at import time* (``code_backend``, ``freeda_sessions``,
``live_turn``, ``usage_metrics``, ...), so they ignore a fixture that runs later.
A test that forgot the matching fixture therefore wrote the real ``~/.freeda``.
This was not theoretical: a stray ``code_backend.new_conversation()`` (reached
from ``workspace.new_session()`` via ``assistant.Z.c``) rewrote the real
``~/.freeda/code_backend.json`` and moved the active conversation pointer while a
code turn was in flight -- the next prompt then continued the wrong conversation
as a brand-new session. Pointing every per-store env override at a throwaway
root *before* the test modules import them keeps the real state untouched; see
decision 0040.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Test modules import each other as flat siblings (``from test_access import
# SAMPLE``). pytest's importlib import mode does not put the test directory on
# sys.path, so add it here once; harmless under the default prepend mode.
TESTS_DIR = str(Path(__file__).resolve().parent)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

#: Every ``~/.freeda``-rooted store the suite may reach, and its file under the
#: throwaway state root. Each name is a documented env override on its module.
_ISOLATED_STATE_ENV = {
    "FREEDA_CODE_BACKEND_SETTINGS": "code_backend.json",
    "FREEDA_CODE_SESSIONS": "code_sessions.json",
    "FREEDA_COPILOT_SESSIONS": "copilot_sessions.json",
    "FREEDA_CONVERSATIONS_DIR": "conversations",
    "FREEDA_LOCK_DIR": "locks",
    "FREEDA_USAGE_LEDGER": "usage.jsonl",
    "FREEDA_LIVE_TURN_FILE": "live_turn.json",
    "FREEDA_LIVE_DIR": "live",
    "FREEDA_SESSIONS_INDEX": "sessions.json",
    # Deliberately *not* FREEDA_SHARED_CHAT: session_model.shared_chat_path()
    # already honours FREEDA_HOME, and tests point it at ``freeda_home``.
    "FREEDA_ATTACHMENTS_DIR": "attachments",
    "FREEDA_THUMB_DIR": "thumbs",
    "FREEDA_APPROVAL_DIR": "approvals",
    "FREEDA_REASONING_DIR": "reasoning",
}

_STATE_ROOT = Path(tempfile.mkdtemp(prefix="freeda-tests-"))


def pytest_configure(config: pytest.Config) -> None:
    """Redirect every per-store path before any test module imports it."""
    for name, rel in _ISOLATED_STATE_ENV.items():
        os.environ[name] = str(_STATE_ROOT / rel)
    # The daily career run reads mail only when this is on. Some imports pull
    # `.env` in via `load_dotenv()` during collection; pin it off so a test run
    # never reaches Gmail (a test that wants it sets it with monkeypatch).
    os.environ["FREEDA_CAREER_EMAIL"] = "0"
    # The Google Calendar source is likewise on in `.env`; leave it for the
    # per-test autouse fixture below, which resets it (and the calendar caches).


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    shutil.rmtree(_STATE_ROOT, ignore_errors=True)


@pytest.fixture(scope="session")
def isolated_state_root() -> Path:
    """The temp root the suite's ``~/.freeda`` stores were redirected to."""
    return _STATE_ROOT


@pytest.fixture(autouse=True)
def _isolate_shared_chat(monkeypatch):
    """Keep a published shared chat off the real home.

    ``local_qwen_client`` captures ``~/.freeda/shared_chat.json`` at import, so
    the ``FREEDA_HOME`` fixture cannot move it. ``session_model`` resolves the
    same file through ``FREEDA_HOME`` (``shared_chat_path``) and is deliberately
    left alone, because tests point *it* at ``freeda_home``.
    """
    from freeda_app.runtime import local_qwen_client as lqc

    monkeypatch.setattr(lqc, "SHARED_CHAT", _STATE_ROOT / "shared_chat.json")
    monkeypatch.setattr(lqc, "SHARED_CHAT_LOCK",
                        _STATE_ROOT / "locks" / "chat_turn.lock")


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


@pytest.fixture(autouse=True)
def _isolate_external_calendar(monkeypatch):
    """Keep the Home calendar's Outlook/Google caches out of unrelated tests.

    ``home_html`` merges both module-global caches, so a test that fills one would
    otherwise poison the next. `.env` also turns Google on; pin it off here so a
    test that wants it enables it itself with ``monkeypatch``.
    """
    import sys

    monkeypatch.delenv("FREEDA_GOOGLE_CALENDAR", raising=False)
    cold = {"at": 0.0, "rows": [], "error": "", "status": "cold"}

    def reset() -> None:
        workspace = sys.modules.get("workspace")
        if workspace is None:
            return
        with workspace._OUTLOOK_CAL_LOCK:
            workspace._OUTLOOK_CAL_CACHE.update(cold)
        with workspace._GOOGLE_CAL_LOCK:
            workspace._GOOGLE_CAL_CACHE.update(cold)

    reset()
    yield
    reset()


@pytest.fixture(autouse=True)
def _isolate_ihsan_flags(monkeypatch):
    """Pin the Ihsan demo flags off so a developer's ``.env`` cannot leak in.

    ``mobile_bridge`` and ``workspace`` call ``load_dotenv(override=True)`` at
    import/startup, so once the real ``.env`` carries ``FREEDA_IHSAN_DEMO_LIVE=1``
    (or the cycle flag) it would otherwise apply to every test — for example
    ``home.inbox_rows`` would serve live rows where a test expects fixtures. A
    test that wants the demo sets the flags itself with ``monkeypatch``.
    """
    for name in ("FREEDA_IHSAN_DEMO", "FREEDA_IHSAN_DEMO_LIVE",
                 "FREEDA_IHSAN_SCAN_CYCLE"):
        monkeypatch.delenv(name, raising=False)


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
    from freeda_app.runtime import code_backend
    from freeda_app.runtime import freeda_sessions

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
    from freeda_app.tools import skill_tools

    skills = tmp_path / "skills"
    skills.mkdir()
    monkeypatch.setattr(skill_tools, "GLOBAL_SKILLS", skills / "freeda_skills.md")
    monkeypatch.setattr(skill_tools, "LOCK_FILE", skills / ".skills.lock")
    monkeypatch.setattr(skill_tools, "HISTORY",
                        skills / "freeda_skill_history.jsonl")
    monkeypatch.setattr(skill_tools, "project_root", lambda: home)
    (home / ".freeda").mkdir(parents=True, exist_ok=True)
    return {"sessions": sessions, "code": home, "skills": skills}
