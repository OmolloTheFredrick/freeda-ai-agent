"""The macOS keep-awake helper used by the bridge and the Expo dev server."""
from __future__ import annotations

import pytest

from freeda_core import keep_awake


class _FakeProc:
    def __init__(self, pid: int):
        self.pid = pid


@pytest.fixture
def calls(tmp_path, monkeypatch):
    """A Darwin host, a private state dir, and no real caffeinate process."""
    monkeypatch.setenv("FREEDA_KEEP_AWAKE_DIR", str(tmp_path))
    monkeypatch.delenv("FREEDA_KEEP_AWAKE", raising=False)
    monkeypatch.setattr(keep_awake, "_platform", lambda: "darwin")
    seen: list[tuple[list[str], dict]] = []

    def fake_popen(argv, **kwargs):
        seen.append((argv, kwargs))
        return _FakeProc(5000 + len(seen))

    monkeypatch.setattr(keep_awake.subprocess, "Popen", fake_popen)
    return seen


def test_no_watcher_off_darwin(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_KEEP_AWAKE_DIR", str(tmp_path))
    monkeypatch.setattr(keep_awake, "_platform", lambda: "linux")
    monkeypatch.setattr(
        keep_awake.subprocess, "Popen",
        lambda *a, **k: pytest.fail("must not spawn caffeinate off macOS"))
    assert keep_awake.start() == 0
    assert not list(tmp_path.iterdir())


def test_opt_out_env_var(calls, monkeypatch):
    monkeypatch.setenv("FREEDA_KEEP_AWAKE", "0")
    assert keep_awake.start() == 0
    assert calls == []


def test_starts_ims_watching_this_pid(calls, tmp_path):
    pid = keep_awake.start()
    assert pid == 5001
    argv, kwargs = calls[0]
    assert argv == ["caffeinate", "-i", "-m", "-s", "-w", str(keep_awake.os.getpid())]
    assert kwargs["start_new_session"] is True
    assert (tmp_path / f"keep_awake.{keep_awake.os.getpid()}.pid").read_text().strip() == "5001"


def test_reuses_the_watcher_across_a_reexec(calls, tmp_path, monkeypatch):
    """os.execv keeps the PID, so the recorded watcher still applies."""
    target = keep_awake.os.getpid()
    (tmp_path / f"keep_awake.{target}.pid").write_text("4321\n", encoding="utf-8")
    monkeypatch.setattr(keep_awake.os, "kill", lambda *a: None)

    class _Result:
        stdout = f"caffeinate -i -m -s -w {target}\n"

    monkeypatch.setattr(keep_awake.subprocess, "run", lambda *a, **k: _Result())
    assert keep_awake.start() == 4321
    assert calls == []


def test_a_recycled_pid_is_not_trusted(calls, tmp_path, monkeypatch):
    target = keep_awake.os.getpid()
    (tmp_path / f"keep_awake.{target}.pid").write_text("4321\n", encoding="utf-8")
    monkeypatch.setattr(keep_awake.os, "kill", lambda *a: None)

    class _Result:
        stdout = "python something-else\n"

    monkeypatch.setattr(keep_awake.subprocess, "run", lambda *a, **k: _Result())
    assert keep_awake.start() == 5001
    assert len(calls) == 1


def test_missing_caffeinate_is_not_fatal(calls, monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError("caffeinate")

    monkeypatch.setattr(keep_awake.subprocess, "Popen", missing)
    assert keep_awake.start() == 0


def test_stop_terminates_the_recorded_watcher(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEDA_KEEP_AWAKE_DIR", str(tmp_path))
    target = keep_awake.os.getpid()
    (tmp_path / f"keep_awake.{target}.pid").write_text("4321\n", encoding="utf-8")
    killed: list[tuple[int, int]] = []

    class _Result:
        stdout = f"caffeinate -i -m -s -w {target}\n"

    monkeypatch.setattr(keep_awake.subprocess, "run", lambda *a, **k: _Result())
    monkeypatch.setattr(keep_awake.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    keep_awake.stop()
    # The liveness probe (signal 0) may run first; the watcher gets SIGTERM.
    assert killed[-1] == (4321, 15)
    assert not (tmp_path / f"keep_awake.{target}.pid").exists()