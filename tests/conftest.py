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
