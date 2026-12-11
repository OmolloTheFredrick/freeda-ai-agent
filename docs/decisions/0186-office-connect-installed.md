# 0186: `office-connect` is installed and importable here

- Date: 2026-12-11
- Status: accepted
- Source: `docs/OFFICE_365_TOOL_PLAN.md` §4 (prerequisite UNKNOWNs); owner asked
  to install the prerequisite

## Question

The Microsoft 365 tool plan (§4) listed its prerequisite — the `office-connect`
MCP server — as not installed and unverified. Is it installed, and where does it
live?

## Finding

`office-connect` is a PyPI package. Installed **0.1.9** (published 2026-11-05) on
2026-12-11 with pipx and Python 3.14.8:

```
pipx install --python /opt/homebrew/bin/python3.14 office-connect
```

- Requires **Python ≥3.14**, so it cannot go in this repo's `.venv` (3.12).
- CLI `~/.local/bin/office-connect`; interpreter
  `~/.local/pipx/venvs/office-connect/bin/python` (3.14.8).
- Stdio entry point is
  `office-connect --keyfile PATH/token.json [--permission-level read_only|drafts|all]`
  or `python -m office_con.mcp_server …` — **not** `office-connect serve` (the
  drafting assumption).
- 38 `o365_*` tools over MS Graph; tiers `read_only` < `drafts` (default) < `all`,
  with a host-wide ceiling in `~/.config/office-connect/policy.json`.
- Tokens and app config at `~/.config/office-connect/token.json` /
  `config.json` (mode 0600) — outside `$FREEDA_HOME`.

Verified: bare `office-connect` prints the subcommand banner; `import
office_con.mcp_server` succeeds in the pipx venv. **Not** signed in — no `login`
was run (it needs the owner's Azure AD app `client-id` / `tenant-id`).

## Consequence

§4 of `docs/OFFICE_365_TOOL_PLAN.md` records these facts and its status line is
updated. The plan is still **not built**. Remaining UNKNOWNs: the real
`tools/list` schemas, runtime tier behaviour, Entra consent, and which identity
it signs in as (which drives the owner-only gate). Highest decision number was
0185, so this is 0186.
