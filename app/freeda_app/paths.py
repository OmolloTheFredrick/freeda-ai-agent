"""The repository root, for modules that spawn or read root-level files.

A few things stay at the checkout root by design (the ``freeda-cli``
directory, the ``.env`` file, the ``assets/`` folder). A module inside the
package cannot find them relative to itself; this is the one place that
knows the checkout root is two levels up (app/freeda_app/paths.py). ``FREEDA_REPO_ROOT``
overrides for unusual layouts.
"""
from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    override = os.environ.get("FREEDA_REPO_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def asset_path(filename: str) -> "Path | None":
    """The first existing location of a root-level asset.

    Images and HTML the surfaces embed live in ``assets/``; generated icon
    PNGs may still sit at the checkout root on machines that ran the icon
    scripts before the move. Returns None when the asset exists nowhere.
    """
    for base in (repo_root() / "assets", repo_root()):
        candidate = base / filename
        if candidate.is_file():
            return candidate
    return None
