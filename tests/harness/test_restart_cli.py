"""Exercise `freeda restart` without opening any window.

Run directly::

    /opt/homebrew/bin/python3 test_restart_cli.py

Every surface's process discovery and ``_launch`` are stubbed, so this checks
only the decision-making: a running surface is asked to restart in place (its
recorded PID gets the signal), a closed one is left alone by ``all``, and an
unknown name is rejected. The real signal delivery is covered by
``test_inplace_restart.py``.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import argparse
import sys
from pathlib import Path

CLI = Path(__file__).resolve().parents[2] / "freeda-cli"
sys.path.insert(0, str(CLI))

import freeda_cli_music as M            # noqa: E402
import freeda_cli_radio as Ra           # noqa: E402
import freeda_cli_restart as R          # noqa: E402
import freeda_cli_video as V            # noqa: E402
import freeda_cli_workspace as W        # noqa: E402

FAILURES: list[str] = []


def check(label: str, ok: bool, detail=None) -> None:
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  <- {detail}"))
    if not ok:
        FAILURES.append(label)


sent: list[int] = []


def fake_request(pid: int) -> bool:
    sent.append(pid)
    return True


# ---------------------------------------------------------------------------
# music
# ---------------------------------------------------------------------------
M.request_restart = fake_request
M._recorded_pid = lambda: 4321
M._music_pids = lambda: [4321]
sent.clear()
rc = M.cmd_music(argparse.Namespace(target=["restart"], mode=None, mini=False))
check("music restart signals the recorded PID", sent == [4321], sent)
check("music restart returns 0", rc == 0, rc)

# Nothing running: restart falls through to opening the full player.
M._recorded_pid = lambda: None
M._music_pids = lambda: []
M._music_processes = lambda: []
M._find_script = lambda: Path("/tmp/music_player.py")
M._find_python = lambda script: Path("/tmp/python")
opened: dict = {}
M._launch = lambda script, python, mode: opened.update(mode=mode) or 0
sent.clear()
rc = M.cmd_music(argparse.Namespace(target=["restart"], mode=None, mini=False))
check("music restart opens the player when none is running",
      opened.get("mode") == "full" and not sent, (opened, sent))

# ---------------------------------------------------------------------------
# video
# ---------------------------------------------------------------------------
V.request_restart = fake_request
V._recorded_pid = lambda kind="video": None
V._player_pids = lambda kind="video": [222] if kind == "video" else []
sent.clear()
rc = V.cmd_video(argparse.Namespace(target=["restart"], mini=False))
check("video restart signals the video player", sent == [222], sent)
check("video restart returns 0", rc == 0, rc)

# ---------------------------------------------------------------------------
# terminal
# ---------------------------------------------------------------------------
R.request_restart = fake_request
R.player_processes = lambda name: [(111, "python", [])] if name == "terminal.py" else []
R.pid_alive = lambda pid: True
sent.clear()
found = R.restart_terminal_running()
check("terminal restart finds and signals the shell", found and sent == [111], sent)

R.player_processes = lambda name: []
sent.clear()
check("terminal restart is a no-op when closed",
      R.restart_terminal_running() is False and not sent, sent)

# ---------------------------------------------------------------------------
# all: restart only what is open, never launch
# ---------------------------------------------------------------------------
R.restart_terminal_running = lambda: False
M.restart_running = lambda: False
Ra.restart_running = lambda: False
W.restart_running = lambda: False
V.restart_running = lambda kind=None: False
opened.clear()
rc = R._restart_all()
check("all with nothing open reports cleanly", rc == 0, rc)
check("all never opens anything", opened == {}, opened)

# ---------------------------------------------------------------------------
# unknown surface
# ---------------------------------------------------------------------------
rc = R._restart_one("bogus")
check("an unknown surface is rejected with 2", rc == 2, rc)

print()
print("FAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
