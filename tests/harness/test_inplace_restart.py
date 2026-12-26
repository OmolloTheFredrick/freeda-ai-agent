"""Exercise the in-place restart: SIGHUP re-execs the app, keeping its PID.

Run directly::

    .venv/bin/python test_inplace_restart.py

It spawns a tiny worker that arms ``inplace_restart`` and records its PID, then
sends SIGHUP and checks the worker came back as the *same* PID (a real in-place
restart, not a fresh process) with its window geometry remembered.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FAILURES: list[str] = []


def check(label: str, ok: bool, detail=None) -> None:
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  <- {detail}"))
    if not ok:
        FAILURES.append(label)


WORKER = r'''
import os, sys, time
sys.path.insert(0, {repo!r})
from freeda_app.runtime import inplace_restart

ledger = sys.argv[1]
flags = sys.argv[2]
mode = sys.argv[3] if len(sys.argv) > 3 else None
with open(ledger, "a") as f:
    f.write(str(os.getpid()) + "\n")

# A deterministic "window" so the saved geometry is checkable.
inplace_restart.track(lambda: (11, 22, 333, 444))
inplace_restart.install("itest", mode=(lambda: mode) if mode else None)

with open(flags, "w") as f:
    f.write("wakeup=" + ("1" if inplace_restart.USING_WAKEUP_FD else "0") + "\n")

while True:
    time.sleep(0.05)
'''


def read_lines(path: Path) -> list[str]:
    try:
        return [line for line in path.read_text().splitlines() if line.strip()]
    except FileNotFoundError:
        return []


def wait_for(predicate, timeout: float = 10.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        ledger = tmp_path / "pids"
        flags = tmp_path / "flags"
        worker = tmp_path / "worker.py"
        worker.write_text(WORKER.format(repo=str(REPO)))

        env = dict(os.environ)
        env["FREEDA_INPLACE_DIR"] = str(tmp_path)
        env["PYTHONPATH"] = str(REPO)

        proc = subprocess.Popen([sys.executable, str(worker), str(ledger), str(flags)],
                                env=env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, text=True)
        try:
            ok = wait_for(lambda: len(read_lines(ledger)) >= 1)
            check("the worker starts and records its PID", ok, read_lines(ledger))
            if not ok:
                return 1
            first = int(read_lines(ledger)[0])

            ok = wait_for(lambda: flags.exists() and flags.read_text().strip() != "")
            check("install() arms before the loop", ok, flags.exists())
            armed = flags.read_text().strip() if ok else ""
            check("the wakeup-fd path is used (works under a GUI run loop)",
                  armed == "wakeup=1", armed)

            check("the worker is alive before the signal",
                  proc.poll() is None, proc.poll())

            os.kill(first, signal.SIGHUP)

            ok = wait_for(lambda: len(read_lines(ledger)) >= 2)
            check("SIGHUP re-execs the worker", ok, read_lines(ledger))
            if not ok:
                return 1

            pids = [int(x) for x in read_lines(ledger)]
            check("the restart keeps the same PID", pids[0] == pids[1], pids)
            check("only one re-exec happened", len(pids) == 2, pids)

            geo = json.loads((tmp_path / "itest-window.json").read_text())
            check("the window geometry is remembered",
                  geo == {"x": 11, "y": 22, "width": 333, "height": 444}, geo)

            # The restarted copy is still running and reachable.
            check("the restarted worker is alive", proc.poll() is None, proc.poll())
        finally:
            try:
                os.kill(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait(timeout=5)

        # -- the geometry is keyed by UI mode ---------------------------------
        # A media player that restarts while minimised must not overwrite the
        # full player's rectangle, so `install(..., mode=...)` names the file
        # after the mode (`itest-mini-window.json`, not `itest-window.json`).
        mledger = tmp_path / "mini.pids"
        mflags = tmp_path / "mini.flags"
        mworker = tmp_path / "worker_mini.py"
        mworker.write_text(WORKER.format(repo=str(REPO)))
        # Clear the plain file scenario 1 wrote, so we can prove the mode-aware
        # run does not touch it.
        (tmp_path / "itest-window.json").unlink(missing_ok=True)
        mproc = subprocess.Popen(
            [sys.executable, str(mworker), str(mledger), str(mflags), "mini"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            ok = wait_for(lambda: len(read_lines(mledger)) >= 1)
            check("a mode-aware worker starts", ok, read_lines(mledger))
            if ok:
                ok = wait_for(lambda: mflags.exists()
                              and mflags.read_text().strip() != "")
                check("the mode-aware worker arms before the loop", ok,
                      mflags.exists())
                os.kill(int(read_lines(mledger)[0]), signal.SIGHUP)
                ok = wait_for(lambda: len(read_lines(mledger)) >= 2)
                check("SIGHUP re-execs the mode-aware worker", ok,
                      read_lines(mledger))
                mpids = [int(x) for x in read_lines(mledger)]
                check("the mode-aware restart keeps the same PID",
                      len(mpids) >= 2 and mpids[0] == mpids[1], mpids)
                mgeo = json.loads((tmp_path / "itest-mini-window.json").read_text())
                check("the UI mode names the saved geometry file",
                      mgeo == {"x": 11, "y": 22, "width": 333, "height": 444}, mgeo)
                check("a mode-aware run does not write the plain-name file",
                      not (tmp_path / "itest-window.json").exists(),
                      sorted(p.name for p in tmp_path.glob("*.json")))
        finally:
            try:
                os.kill(mproc.pid, signal.SIGKILL)
            except OSError:
                pass
            mproc.wait(timeout=5)

    print()
    print("FAILURES:", FAILURES or "none")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
