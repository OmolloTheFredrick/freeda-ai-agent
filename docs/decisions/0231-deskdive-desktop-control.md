# 0231: DeskDive is Freeda's desktop-control provider (supersedes 0211)

- Date: 2026-12-18
- Status: accepted
- Source: the owner's request to give Freeda desktop control through DeskDive and
  to ground an implementation plan; supersedes 0211 (Open Skydive).

## Question

Can DeskDive's MCP server be Freeda's desktop-control base tool, and what does
this repo already provide for it?

## Finding

- **Reusable pieces exist.** `mcp_stdio.MCPSession` (`mcp_stdio.py:59`) gives one
  long-lived stdio session with `.call`/`.list_tools`/`run_blocking`
  (`timeout=60`, `:41`); `m365_session.py:92` is the pattern for a flag-gated MCP
  transport module (`enabled`, `launcher`, `available`, `setup_hint`,
  `owner_only_error`, `gate`); tools are appended in `agent.select_tools()`
  (`agent.py:187`, e.g. `app_tools` `:219-223`, `sysinfo` `:238-242`); mode lists
  are in `freeda.modes.json` (`work`/`terminal` `*`, `chat`/`plan`/`voice`
  explicit, `research`/`review` read-only); side-effect gating is
  `freeda_core/policy.py:30-93`; approvals are `approvals.py:161, 342`
  (`DEFAULT_TIMEOUT = 300.0`, fail-closed) with `approval_relay.py:24-27`;
  surfaces are `surface.py:23-37, 96, 172`.
- **Two hazards for DeskDive's Confirm gate.** `mcp_stdio.MCPSession.call`
  reconnects and **retries once** on any exception (`mcp_stdio.py:99-102`) —
  unsafe for a desktop action; and `run_blocking`'s 60 s default is shorter than
  the 300 s approval timeout, so a `desktop_act` that pauses in `Reviewing` will
  hit both.
- **Corrections to the brief.** `freeda_tools.json` is slash-command metadata
  (`cmd`, `desc`, `source`), not the tool registry; mode lists are in
  `freeda.modes.json` (decision 0184), not `freeda_tools.json`;
  `freeda_cli_backends.py` is under `freeda-cli/`.
- **Nothing from the Open Skydive plan was built:** no `desktop_control_tool.py`,
  and grep for `FREEDA_DESKTOP_CONTROL|desktop_control|skydive` in `*.py`/`*.json`
  returns nothing. 0211's provider choice is superseded.
- **DeskDive is not installed here** (`deskdive` not on PATH, not in pipx) and is
  absent from the repo; the six tool names, the Confirm-gate response shape and
  macOS/arm64 support are **UNKNOWN** until DD0. Host is macOS 15.1.1 arm64,
  Node v24.3.0, `mcp` importable.

## Consequence

- Plan: `docs/DESKDIVE_PLAN.md` (proposed phases `DD0`–`DD5`). DeskDive replaces
  Open Skydive as the desktop-control provider; `docs/DESKTOP_CONTROL_PLAN.md` is
  marked superseded and 0211's status points here.
- Retained invariants: flag `FREEDA_DESKDIVE` default off; owner-only; approval
  per call; never bypass DeskDive's Confirm gate; untrusted screen content
  (propose only); no retry on desktop actions; v1 Mac surfaces only.
- Open questions for the owner (track ID, one tool vs six, modes, surfaces,
  install) are listed in §11 of the plan.
- Highest decision was 0230.