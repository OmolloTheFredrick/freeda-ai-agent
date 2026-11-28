# 0120: the workspace loads `.env` at startup

- Date: 2026-11-29
- Status: confirmed
- Source: turn failure recovery rollout (decisions 0116–0119)

## Question

The turn recovery card is gated by `FREEDA_TURN_RECOVERY_UI`, set to `1` only in
the project `.env`. Can that value live in `.env` alone, with no export in the
launch environment?

## Finding

The desktop workspace window runs as its own process, started by the app tool
(`apps.py._start`, which copies `os.environ` for the child) or by the CLI
(`freeda-cli/freeda_cli_workspace.py._launch`, which does the same). It is a child
of the long-lived `freeda.py --mini` parent, so it inherits that parent's
environment. `freeda.py` calls `load_dotenv()` once, at its own startup, and
`workspace.py` did not load `.env` itself. A flag added to `.env` after the parent
started therefore never reached a restarted window: a fresh `import workspace`
with no exported flag built `PAGE` with recovery off (observed
`FREEDA_TURN_RECOVERY_ENABLED in PAGE: False`).

## Consequence

`workspace.py` loads `.env` itself at startup, before it builds `PAGE`
(`workspace.load_env`, called under `if __name__ == "__main__"`), so the value
needs to live only in `.env`. The load is guarded to the script entry point so
`freeda.py`'s in-process import keeps the environment it already loaded, and the
test suite — which imports, never runs, the module — does not pull real `.env`
values into its isolated environment. `mobile_bridge.py` already loads `.env`
with `override=True`; the workspace does the same so the file wins over a stale
inherited value. The flag still defaults off when the file does not set it.
