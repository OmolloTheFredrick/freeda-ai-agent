"""The owner's career agent: profile, job store, briefing, tailoring, apply.

This package is the core; ``career_tools.py`` at the repo root holds the
``BaseTool`` adapters. Everything lives under
``<home>/principals/owner/career/`` (0600 files, 0700 directories), so
``FREEDA_HOME`` moves the whole tree and tests never touch the real one.

CA1 ships the profile and the SQLite job store. Search, scoring, the daily
briefing and tailoring follow in later phases (see
``docs/CAREER_AGENT_PLAN.md``).
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import paths

#: Master flag. Off by default: no tool is registered and no file is touched.
FLAG = "FREEDA_CAREER"
OWNER = "owner"


def enabled(env: dict[str, str] | None = None) -> bool:
    """Whether the career agent is switched on (``FREEDA_CAREER``, default off)."""
    value = str((env if env is not None else os.environ).get(FLAG, "0")).strip().lower()
    return value not in ("", "0", "false", "no", "off")


def root() -> Path:
    """The owner's career directory (it may not exist yet)."""
    return paths.principal_root(OWNER) / "career"


def ensure_root() -> Path:
    """Create the career directory (0700) and return it."""
    return paths.ensure_private_dir(root())


def forget() -> bool:
    """Remove the whole career tree, browser profile included. ``False`` if absent."""
    import shutil

    target = root()
    if not target.exists():
        return False
    shutil.rmtree(target, ignore_errors=True)
    return True
