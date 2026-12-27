"""Shared git/GitHub helpers and page fragments for Freeda's IDE git panel and GitHub manager.

Safe by construction: no shell, argument lists only, validated refs, shas and paths, bounded
output and time. There is deliberately no push, pull, reset --hard, clean, rebase or force
anywhere in this module: the UI can look, stage, unstage, commit, switch branches and fetch.
Everything an AI action returns is text for a person to read; nothing is executed from it.

AI wiring: ``set_ai(fn)`` installs ``fn(system, user, tier) -> str``. Without it the module
tries ``local_qwen_client`` (UNKNOWN signature: see ``_default_ai``) and otherwise falls back to
offline heuristics, so every button still does something useful.
"""

# Split into function-focused modules on 2026-12-20 (AGENTS.md 700-line rule);
# this facade keeps every existing ``gitkit.X`` reference working.
from freeda_app.shared.gitkit_core import *  # noqa: F401,F403
from freeda_app.shared.gitkit_core import GitError, Repo, clip, valid_ref, valid_sha  # noqa: F401
from freeda_app.shared.gitkit_github import *  # noqa: F401,F403
from freeda_app.shared.gitkit_github import GitHub, rollup  # noqa: F401
from freeda_app.shared.gitkit_ai import *  # noqa: F401,F403
from freeda_app.shared.gitkit_ai import (  # noqa: F401
    ai_action, ai_run, brains_complete, fallback_commit_message, set_ai, strip_think,
)
from freeda_app.shared.gitkit_pages import *  # noqa: F401,F403
from freeda_app.shared.gitkit_pages import GRAPH_CSS, GRAPH_JS, PANEL_CSS, PANEL_JS, now  # noqa: F401
