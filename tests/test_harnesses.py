"""Root-level standalone harnesses, run under pytest so they are collected.

Decision `0001` keeps the standalone ``test_*.py`` scripts as hand-run checks
(they now live in ``tests/harness/``),
so this does not rewrite them: it runs the offline ones as subprocesses with the
project venv, and a plain ``pytest`` now exercises them too. Credential- or
network-dependent scripts (``scripts/check_jira_connection.py``) stay manual.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = Path(__file__).resolve().parent / "harness"

#: Offline harnesses that a plain ``pytest`` should cover. Each is its own
#: script with a ``FAILURES: ...`` line and a non-zero exit on failure.
HARNESSES = (
    "test_brain_rotation.py",
    "test_codex_accounts.py",
    "test_memory_features.py",
    "test_inplace_restart.py",
    "test_media_history.py",
    "test_opencode_permissions.py",
    "test_restart_cli.py",
    # test_telegram_bridge.py is excluded for now: it expects PHONE_MODES in
    # mobile_bridge, which this main does not have — the harness fails on
    # pristine main too (verified 2026-12-19). Reinstate once the feature
    # or the harness is reconciled.
)


@pytest.mark.parametrize("name", HARNESSES)
def test_root_harness_passes(name: str) -> None:
    script = HARNESS_DIR / name
    assert script.exists(), f"missing harness {name}"
    import os
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120, env=env,
    )
    assert proc.returncode == 0, (
        f"{name} failed (exit {proc.returncode})\n"
        f"--- stdout (tail) ---\n{proc.stdout[-4000:]}\n"
        f"--- stderr (tail) ---\n{proc.stderr[-2000:]}"
    )
