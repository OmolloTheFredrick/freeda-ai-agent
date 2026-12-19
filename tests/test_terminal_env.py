"""Freeda Terminal must not pass the host app's PYTHONPATH to the shell.

The terminal app runs with a ``PYTHONPATH`` pointing at its own interpreter's
site-packages. A different Python started in the shell (the Python 3.14
``office-connect`` MCP, for one) would then import those wheels and crash with a
pydantic / pydantic_core mismatch. The inherited value is stripped; a value the
login shell sets itself is kept.
"""
from __future__ import annotations

from freeda_app.surfaces import terminal


class _Done:
    def __init__(self, stdout: bytes) -> None:
        self.stdout = stdout


def test_login_env_strips_the_inherited_python_path(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/repo/.venv/lib/python3.12/site-packages")
    monkeypatch.setenv("PYTHONHOME", "/somewhere/else")
    monkeypatch.setattr(terminal.subprocess, "run",
                        lambda *a, **k: _Done(b"PATH=/usr/bin\0"))
    env = terminal._login_env("/bin/zsh")
    assert "PYTHONPATH" not in env
    assert "PYTHONHOME" not in env
    assert env["PATH"] == "/usr/bin"


def test_login_env_keeps_a_python_path_the_login_shell_sets(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/leaked")
    # The login shell's own env output re-adds a deliberate PYTHONPATH.
    monkeypatch.setattr(terminal.subprocess, "run",
                        lambda *a, **k: _Done(b"PATH=/usr/bin\0PYTHONPATH=/mine\0"))
    env = terminal._login_env("/bin/zsh")
    assert env["PYTHONPATH"] == "/mine"
