"""The repository root, for modules that spawn or read root-level files.

A few things stay at the checkout root by design (the ``freeda-cli``
directory, the ``.env`` file). A module inside the package cannot find them
relative to itself; this is the one place that knows the checkout root is two
levels up (app/freeda_app/paths.py). ``FREEDA_REPO_ROOT`` overrides for
unusual layouts. The frontend assets the surfaces embed are package data:
they live in ``freeda_app/assets/`` inside the installable package.
"""
from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    override = os.environ.get("FREEDA_REPO_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def assets_dir() -> Path:
    """The package-data assets directory inside ``freeda_app``."""
    return Path(__file__).resolve().parent / "assets"


def asset_path(filename: str) -> "Path | None":
    """The first existing location of an asset.

    Images and HTML the surfaces embed are package data in
    ``freeda_app/assets/``; generated icon PNGs may sit at the checkout root
    or its legacy ``assets/`` folder on machines that ran the icon scripts
    before the move into the package. Returns None when the asset exists
    nowhere.
    """
    for base in (assets_dir(), repo_root() / "assets", repo_root()):
        candidate = base / filename
        if candidate.is_file():
            return candidate
    return None
