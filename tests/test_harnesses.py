"""Root-level standalone harnesses, run under pytest so they are collected.

Decision `0001` keeps the top-level ``test_*.py`` scripts as hand-run checks,
so this does not rewrite them: it runs the offline ones as subprocesses with the
project venv, and a plain ``pytest`` now exercises them too. Credential- or
network-dependent scripts (``test_jira.py``) stay manual.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

#: Offline harnesses that a plain ``pytest`` should cover. Each is its own
#: script with a ``FAILURES: ...`` line and a non-zero exit on failure.
HARNESSES = (
    "test_brain_rotation.py",
    "test_codex_accounts.py",
    "test_memory_features.py",
)


@pytest.mark.parametrize("name", HARNESSES)
def test_root_harness_passes(name: str) -> None:
    script = ROOT / name
    assert script.exists(), f"missing harness {name}"
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, (
        f"{name} failed (exit {proc.returncode})\n"
        f"--- stdout (tail) ---\n{proc.stdout[-4000:]}\n"
        f"--- stderr (tail) ---\n{proc.stderr[-2000:]}"
    )
