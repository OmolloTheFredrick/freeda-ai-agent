"""Freeda CLI entry point and command-line parser."""
from __future__ import annotations

import argparse
import subprocess
import sys

from freeda_cli_power import cmd_power_down, cmd_power_up
from freeda_cli_status import cmd_config, cmd_detect, cmd_status
from freeda_cli_wake import cmd_wake
from freeda_cli_agent import cmd_agent
from freeda_cli_code_brain import cmd_code_brain
from freeda_cli_brain import cmd_brain
from freeda_cli_codex import cmd_codex
from freeda_cli_copilot import cmd_copilot
from freeda_cli_exit import cmd_exit
from freeda_cli_refresh import cmd_refresh
from freeda_cli_restart import cmd_restart
from freeda_cli_radio import cmd_radio
from freeda_cli_music import cmd_music
from freeda_cli_video import cmd_video
from freeda_cli_movie import cmd_movie
from freeda_cli_tv import cmd_tv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="freeda",
        description="Freeda — desktop AI assistant control panel.",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output.")
    sub = parser.add_subparsers(dest="command", required=True)

    power = sub.add_parser("power", help="Start or stop the inference backend.")
    power_sub = power.add_subparsers(dest="power_cmd", required=True)

    up = power_sub.add_parser("up", help="Start the inference backend.")
    up.add_argument("--backend", choices=["auto", "mlx", "llamacpp", "ollama", "lmstudio"],
                    default=None, help="Override backend selection.")
    up.add_argument("--port", type=int, default=None, help="Override port.")
    up.add_argument("--model", default=None, help="Override model (path, repo:quant, or tag).")
    up.add_argument("--host", default=None, help="Address to bind to (default: 127.0.0.1).")
    up.set_defaults(func=cmd_power_up)

    down = power_sub.add_parser("down", help="Stop the running backend.")
    down.set_defaults(func=cmd_power_down)

    status = sub.add_parser("status", help="Show backend state and health.")
    status.set_defaults(func=cmd_status)

    config = sub.add_parser("config", help="Show the effective configuration.")
    config.set_defaults(func=cmd_config)

    detect = sub.add_parser("detect", help="List installed backends.")
    detect.set_defaults(func=cmd_detect)

    wake = sub.add_parser(
        "wake",
        help="Start the backend if needed and launch Freeda in the background "
             "(returns promptly). Backend stays up until power down. Opens the "
             "big orb alone; `wake mini|full|dashboard` pick other windows, "
             "`wake workspace` opens the workspace, `wake terminal [dir]` opens "
             "Freeda Terminal, and `wake agent` runs the terminal agent. `--debug-mode` stays attached and streams logs.",
    )
    wake.add_argument("--backend", choices=["auto", "mlx", "llamacpp", "ollama", "lmstudio"],
                      default=None, help="Backend to start if none is running.")
    wake.add_argument("--port", type=int, default=None, help="Override port if starting.")
    wake.add_argument("--model", default=None, help="Override model if starting.")
    wake.add_argument("--app", default=None, help="Path to freeda.py (default: auto-detect).")
    wake.add_argument("--mini", "-m", action="store_true",
                      help="Open only the launcher orb, with its full panel and "
                           "quick input. Same as `freeda wake mini`.")
    wake.add_argument("--full", action="store_true",
                      help="Open both orbs (launcher + big). Same as `freeda wake full`.")
    wake.add_argument("--dashboard", action="store_true",
                      help="Open everything: both orbs plus the clock, system, Jira, "
                           "news, and recent-work widgets and the workspace overlay. "
                           "Same as `freeda wake dashboard`.")
    wake.add_argument("--debug-mode", "-d", action="store_true",
                      help="Stay attached and stream the app's diagnostics to the "
                           "terminal, per process, instead of detaching.")
    wake.add_argument("app_args", nargs=argparse.REMAINDER,
                      help="Extra args forwarded to the app. A leading `mini`, "
                           "`full`, `dashboard`, `workspace`, `terminal`, or `agent` selects "
                           "the variant (use `--` before other args).")
    wake.set_defaults(func=cmd_wake)

    agent = sub.add_parser(
        "agent",
        help="Run agent.py (PyClaw terminal REPL) against the backend. "
             "Backend stays up until `freeda power down`.",
    )
    agent.add_argument("--backend", choices=["auto", "mlx", "llamacpp", "ollama", "lmstudio"],
                       default=None, help="Backend to start if none is running.")
    agent.add_argument("--port", type=int, default=None, help="Override port if starting.")
    agent.add_argument("--model", default=None, help="Override model if starting.")
    agent.add_argument("--agent", default=None, help="Path to agent.py (default: auto-detect).")
    agent.add_argument("agent_args", nargs=argparse.REMAINDER,
                       help="Extra args forwarded to agent.py (use `--` before them).")
    agent.set_defaults(func=cmd_agent)

    code_brain = sub.add_parser(
        "code-brain",
        help="Set the model OpenCode (Freeda's code mode) will use.",
    )
    code_brain.add_argument("model", help="Model id, e.g. anthropic/claude-sonnet-4-5")
    code_brain.add_argument("--update-pyclaw", action="store_true",
                            help="Also update ~/.pyclaw/pyclaw.json when opencode is active.")
    code_brain.add_argument("--no-persist-env", action="store_true",
                            help="Do not write FREEDA_OPENCODE_MODEL to the .env file.")
    code_brain.add_argument("--env-file", default=None,
                            help="Path to the .env file to edit (default: auto-detect).")
    code_brain.set_defaults(func=cmd_code_brain)

    brain = sub.add_parser(
        "brain",
        help="Show or set the base, work, and code brains (each a chain of "
             "provider+model candidates). `freeda brain code ...` also sets the "
             "model OpenCode uses.",
    )
    brain.add_argument("action", nargs="?", default="show",
                       help="base|think|code (set the chain head), health, keys, "
                            "reset, prune, check, rotate, import-pyclaw, import-opencode, "
                            "or show (default).")
    brain.add_argument("rest", nargs="*",
                       help="provider [model], or the provider and keys for `keys`.")
    brain.add_argument("--chain", default=None,
                       help="Comma-separated providers for the brain's chain, "
                            "e.g. `--chain mlx,tokenharbor,openrouter`.")
    brain.add_argument("--key", default=None,
                       help="API key for the chain-head candidate, or the key "
                            "to promote for `freeda brain rotate` (full value, "
                            "last six characters, or keysgeneral email).")
    brain.add_argument("--base-url", dest="base_url", default=None,
                       help="Override the chain-head candidate's baseUrl.")
    brain.add_argument("--keys", default=None,
                       help="Comma-separated key pool for `freeda brain keys`.")
    brain.add_argument("--model", default=None,
                       help="Model used to probe keys for `freeda brain check` "
                            "and `freeda brain rotate`.")
    brain.add_argument("--no-usage", dest="no_usage", action="store_true",
                       help="Show brains without reading per-key usage/limits.")
    brain.add_argument("--fresh", action="store_true",
                       help="Re-read usage/limits instead of the 5-minute cache.")
    brain.add_argument("--chat", action="store_true",
                       help="Force a chat probe for `freeda brain check`, even "
                            "when the recorded quota verdict is still fresh.")
    brain.add_argument("--next", action="store_true",
                       help="For `freeda brain rotate`: promote the key after "
                            "the current lead instead of probing for one.")
    brain.add_argument("--no-probe", dest="no_probe", action="store_true",
                       help="For `freeda brain rotate`: reorder from cached "
                            "metadata without any network probe.")
    brain.add_argument("--dry-run", dest="dry_run", action="store_true",
                       help="For `freeda brain rotate`: show the new order "
                            "without writing it.")
    brain.add_argument("--brain-name", dest="brain_name", default=None,
                       help="For `freeda brain rotate`: only clear cooldowns "
                            "for this brain (base, think, or code).")
    brain.set_defaults(func=cmd_brain)

    codex = sub.add_parser(
        "codex",
        help="Show or set the codex-accounts aliases Freeda's Codex code mode "
             "rotates through when an account runs out of quota.",
    )
    codex.add_argument("action", nargs="?", default="show",
                       help="show (default), chain, rotate, reset, or check.")
    codex.add_argument("rest", nargs="*", help="Aliases for chain/rotate/reset/check.")
    codex.add_argument("--off", action="store_true", help="For `chain`: disable rotation.")
    codex.add_argument("--all", action="store_true",
                       help="For `chain`: append every saved codex-accounts alias not yet in the chain.")
    codex.set_defaults(func=cmd_codex)

    copilot = sub.add_parser(
        "copilot",
        help="Show the GitHub Copilot account, model and usage limits code mode uses.",
    )
    copilot.add_argument("--json", action="store_true", help="Print the raw quota response.")
    copilot.set_defaults(func=cmd_copilot)

    exit_parser = sub.add_parser(
        "exit",
        help="Close the running Freeda orb (same as Ctrl+C). Backend stays up.",
    )
    exit_parser.set_defaults(func=cmd_exit)

    refresh = sub.add_parser(
        "refresh",
        help="Close the running Freeda orb and wake it again (backend stays up).",
    )
    refresh.add_argument("--backend", choices=["auto", "mlx", "llamacpp", "ollama", "lmstudio"],
                         default=None, help="Backend to start if none is running.")
    refresh.add_argument("--port", type=int, default=None, help="Override port if starting.")
    refresh.add_argument("--model", default=None, help="Override model if starting.")
    refresh.add_argument("--app", default=None, help="Path to freeda.py (default: auto-detect).")
    refresh.add_argument("--debug-mode", "-d", action="store_true",
                         help="Stream the orb's diagnostics to the terminal, per process.")
    refresh.add_argument("app_args", nargs=argparse.REMAINDER,
                         help="Extra args forwarded to freeda.py (use `--` before them).")
    refresh.set_defaults(func=cmd_refresh)

    restart = sub.add_parser(
        "restart",
        help="Restart a Freeda surface in place (same PID and place on screen): "
             "workspace, terminal, radio, music, video, or movie.",
    )
    restart.add_argument(
        "surfaces", nargs="*", default=["all"],
        help="workspace | terminal | radio | music | video | movie | all. "
             "With no surface (or 'all') every open surface is restarted and "
             "nothing new is opened; a named surface is opened if it is not "
             "already running.",
    )
    restart.set_defaults(func=cmd_restart)

    radio = sub.add_parser(
        "radio",
        help="Open the radio mini player on a local FM station (no backend needed).",
    )
    radio.add_argument(
        "station", nargs="*", default=[],
        help="Station key (e.g. kiss, classic), 'list' to print the stations, "
             "or 'off' to stop. Omit to open the default station's mini player. "
             "Add 'tv' to play on the Android TV.",
    )
    radio.add_argument(
        "--full", action="store_true",
        help="Open the expanded window with the saved stations.",
    )
    radio.set_defaults(func=cmd_radio)

    music = sub.add_parser(
        "music",
        help="Open the standalone music player (no backend needed).",
    )
    music.add_argument(
        "target", nargs="*", default=[],
        help="'full' (default) opens the window, 'mini' opens the compact bar, "
             "'off' closes it. Give a song/URL and add 'tv' to play on the TV.",
    )
    music.add_argument(
        "--mini", "-m", action="store_true",
        help="Open the compact bar (same as 'freeda music mini').",
    )
    music.set_defaults(func=cmd_music)

    video = sub.add_parser(
        "video",
        help="Open the standalone video player (no backend needed).",
    )
    video.add_argument(
        "target", nargs="*", default=[],
        help="Optional video URL or search to open. Use 'mini' for the compact "
             "bar or 'off' to close it. Add 'tv' to play on the Android TV.",
    )
    video.add_argument(
        "--mini", "-m", action="store_true",
        help="Open the compact bar (same as 'freeda video mini').",
    )
    video.set_defaults(func=cmd_video)

    tv = sub.add_parser(
        "tv",
        help="Control the Freeda TV app: install it, check it, or play media on it.",
    )
    tv.add_argument(
        "rest", nargs="*", default=[],
        help="status | connect | install | stop | radio <station> | "
             "music <query> | video <query> | play <kind> <target>.",
    )
    tv.set_defaults(func=cmd_tv)

    movie = sub.add_parser(
        "movie",
        help="Open the movie player, or search a movie/show and play it (no backend needed).",
    )
    movie.add_argument(
        "query", nargs="*", default=[],
        help="Movie or show title to search, a provider URL to open, or 'off' to "
             "close the movie player. Omit it to open the player with search.",
    )
    movie.add_argument(
        "--mini", "-m", action="store_true",
        help="Open the compact video bar.",
    )
    movie.add_argument(
        "--pick", type=int, default=None, metavar="N",
        help="Play the Nth search result (1-based) instead of asking.",
    )
    movie.add_argument(
        "--list", action="store_true",
        help="List the search results and exit.",
    )
    movie.add_argument(
        "--url", action="store_true",
        help="Print the resolved stream URL and exit.",
    )
    movie.set_defaults(func=cmd_movie)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\n✗ Interrupted.", file=sys.stderr)
        return 130
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"✗ Unable to run the requested command: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
