"""The suite must never read or write the real ``~/.freeda``.

Several store modules resolve ``Path.home() / ".freeda"`` *at import time* and
so ignore the ``freeda_home`` fixture, which runs later. A single test that
forgot the matching fixture could then rewrite the real ``code_backend.json``
and move the live conversation pointer mid-turn -- exactly what happened when a
stray ``workspace.new_session()`` minted ``c-1795604017`` during an in-flight
code turn, so the owner's next prompt continued as a brand-new session.
``pytest_configure`` now points every store's env override at a throwaway root
(decision 0040); these assertions guard that it stays that way.
"""
from __future__ import annotations

from pathlib import Path


def _real_freeda() -> Path:
    return Path.home() / ".freeda"


def test_store_paths_never_point_at_the_real_freeda(isolated_state_root):
    from freeda_app.runtime import code_backend
    from freeda_app.runtime import freeda_sessions
    from freeda_app.runtime import live_turn
    from freeda_app.runtime import local_qwen_client
    from freeda_app.runtime import usage_metrics

    targets = {
        "code_backend.SETTINGS": code_backend.SETTINGS,
        "code_backend.SESSIONS": code_backend.SESSIONS,
        "code_backend.CONVERSATION_DIR": code_backend.CONVERSATION_DIR,
        "code_backend.LOCK_DIR": code_backend.LOCK_DIR,
        "usage_metrics.LEDGER": usage_metrics.LEDGER,
        "freeda_sessions.INDEX_PATH": freeda_sessions.INDEX_PATH,
        "live_turn._base_path()": live_turn._base_path(),
        "local_qwen_client.SHARED_CHAT": local_qwen_client.SHARED_CHAT,
    }
    real = _real_freeda()
    for name, path in targets.items():
        path = Path(path)
        assert isolated_state_root in path.parents, name
        assert path != real and real not in path.parents, name


def test_new_conversation_writes_the_throwaway_store(isolated_state_root):
    """The exact leak: ``new_session`` minted a conversation in real state."""
    from freeda_app.runtime import code_backend

    before = code_backend.settings()
    try:
        minted = code_backend.new_conversation()
        assert minted.startswith("c-")
        assert code_backend.conversation() == minted
        # It landed under the throwaway root, never in ``~/.freeda``.
        assert code_backend.SETTINGS == isolated_state_root / "code_backend.json"
        assert code_backend.SETTINGS.exists()
    finally:
        # Leave the shared store as we found it for later tests.
        code_backend.update(conversation=before["conversation"],
                            conversations=before["conversations"])
