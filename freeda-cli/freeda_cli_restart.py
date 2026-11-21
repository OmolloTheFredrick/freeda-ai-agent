"""`freeda restart` — restart a Freeda surface in place, keeping its PID.

Each surface is a detached window that records its PID; the app arms a SIGHUP
handler and re-executes itself (see ``inplace_restart``), so a restart keeps the
PID, the process group and the recorded run state — the window simply reappears
where it was, unlike ``off`` followed by a fresh launch.

    freeda restart              restart everything that is open
    freeda restart music        restart the music player in place (open it if not running)
    freeda restart all          same as no argument

Each surface also accepts ``restart`` on its own command, e.g.
``freeda music restart`` / ``freeda wake workspace restart``; this command is the
single entry point that can reach every one, including ``terminal``.
"""
from __future__ import annotations

import argparse
import sys

from freeda_cli_utils import pid_alive, player_processes, request_restart

_SURFACES = ("workspace", "terminal", "radio", "music", "video", "movie")

# Friendly spellings for the surface names.
_ALIASES = {"ws": "workspace", "movies": "movie", "film": "movie", "films": "movie"}


# ---------------------------------------------------------------------------
# Terminal (its own command is `freeda wake terminal`, so it lives here)
# ---------------------------------------------------------------------------
def _terminal_pids() -> list[int]:
    return [pid for pid, _comm, _tail in player_processes("terminal.py")
            if pid_alive(pid)]


def restart_terminal_running() -> bool:
    """Ask a live Freeda Terminal to restart in place. False when none is open."""
    pids = _terminal_pids()
    if not pids:
        return False
    print(f"→ Restarting Freeda Terminal in place (pid {pids[0]})...")
    ok = False
    for pid in pids:
        ok = request_restart(pid) or ok
    print("✓ Freeda Terminal restarting" if ok else "✗ Could not reach Freeda Terminal")
    return True


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
def _restart_one(name: str) -> int:
    """Restart (or, for a named surface, launch) a single surface."""
    if name == "workspace":
        from freeda_cli_workspace import cmd_workspace

        return cmd_workspace(argparse.Namespace(action="restart", debug=False, log=None))
    if name == "terminal":
        if restart_terminal_running():
            return 0
        print("→ Freeda Terminal is not open. Open it with: freeda wake terminal")
        return 0
    if name == "radio":
        from freeda_cli_radio import cmd_radio

        return cmd_radio(argparse.Namespace(station=["restart"], full=False))
    if name == "music":
        from freeda_cli_music import cmd_music

        return cmd_music(argparse.Namespace(target=["restart"], mode=None, mini=False))
    if name == "video":
        from freeda_cli_video import cmd_video

        return cmd_video(argparse.Namespace(target=["restart"], mini=False))
    if name == "movie":
        from freeda_cli_movie import cmd_movie

        return cmd_movie(argparse.Namespace(query=["restart"], mini=False,
                                            pick=None, list=False, url=False))
    print(f"✗ Unknown surface '{name}'.", file=sys.stderr)
    print(f"  Choose one of: {', '.join(_SURFACES)}, all", file=sys.stderr)
    return 2


def _restart_all() -> int:
    """Restart every open surface; open nothing that is closed."""
    from freeda_cli_music import restart_running as music_restart
    from freeda_cli_radio import restart_running as radio_restart
    from freeda_cli_video import KIND_MOVIE, KIND_VIDEO
    from freeda_cli_video import restart_running as player_restart
    from freeda_cli_workspace import restart_running as workspace_restart

    restarted: list[str] = []
    if workspace_restart():
        restarted.append("workspace")
    if restart_terminal_running():
        restarted.append("terminal")
    if radio_restart():
        restarted.append("radio")
    if music_restart():
        restarted.append("music")
    if player_restart(KIND_VIDEO):
        restarted.append("video")
    if player_restart(KIND_MOVIE):
        restarted.append("movie")

    if not restarted:
        print("→ Nothing is open to restart.")
    else:
        print(f"✓ Restarted in place: {', '.join(restarted)}")
    return 0


def cmd_restart(args: argparse.Namespace) -> int:
    """Restart the named surfaces (or everything open) in place."""
    raw = [str(s).strip().lower()
           for s in (getattr(args, "surfaces", None) or []) if str(s).strip()]
    names = [_ALIASES.get(n, n) for n in raw]

    if not names or "all" in names:
        print("⚡ Freeda restart")
        print("─" * 40)
        return _restart_all()

    rc = 0
    for name in names:
        rc = _restart_one(name) or rc
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda restart")
    parser.add_argument("surfaces", nargs="*", default=["all"])
    raise SystemExit(cmd_restart(parser.parse_args()))
