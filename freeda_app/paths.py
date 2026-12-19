"""The repository root, for modules that spawn or read root-level files.

Several root scripts stay at the checkout root by design (launchers and
spawn-targets: ``agent.py``, ``dictate.py``, ``lyric_search.py``,
``notify_helper.py``, the ``freeda-cli`` directory, the ``.env`` file). A
module inside the package cannot find them relative to itself; this is the
one place that knows the checkout root is the package's parent.
``FREEDA_REPO_ROOT`` overrides for unusual layouts.
"""
from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    override = os.environ.get("FREEDA_REPO_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parent.parent
