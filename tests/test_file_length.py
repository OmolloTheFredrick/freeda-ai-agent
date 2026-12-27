"""The 700-line file rule — see AGENTS.md and scripts/check_file_length.py."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_python_file_exceeds_its_length_budget():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_file_length.py")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
