# 0211: Desktop control wraps Open Skydive (grounded)

- Date: 2026-12-16
- Status: superseded by 0231
- Superseded by: `0231-deskdive-desktop-control.md` (2026-12-18)
- Source: the owner's plan to implement "openskydive" as a base tool; asked to
  ground it, then approved the recommended defaults.

## Question

Is wrapping **Open Skydive** (`Valen-Team/open-skydive`) as a PyClaw tool sound,
and what has to change in this repo for it to work?

## Finding

- **The project is real** (checked 2026-12-16): `Valen-Team/open-skydive` is
  Apache-2.0, cross-platform, and its `desktop/mcp.mjs` is a zero-dependency Node
  stdio MCP server (Node ≥22.12) exposing exactly six tools —
  `skydive_observe|locate|decide|annotate|act|stop`. `skydive_act` is **dry-run by
  default**; it executes only with `live:true` **and** a connected desktop bridge
  (`SKYDIVE_MCP_PORT`/`SKYDIVE_MCP_TOKEN`, 127.0.0.1, Bearer). `observe` returns an
  **image** block; `locate`/`decide` call Valen-Decision (hosted by default).
- **The proposed snippet has repo errors:** `office_tools.py`/`zoom_tools.py` do
  not exist; `approvals.request_approval` takes `options: list[dict]` (not tuples)
  with `approve_label`/`deny_label`, and is blocking; tools are registered in
  `agent.discover_tools()` + `context.DEFAULT_MODE_TOOL_NAMES`/`freeda.modes.json`
  (not `agent.select_tools()`); a raw `tools/call` without `initialize`, no `id`
  match, unhandled `result.isError`, and an undrained `stderr=PIPE` are fragile;
  `desktop_control` would not be `SIDE_EFFECT_PATTERNS`-classified.
- **A reusable MCP client already exists:** `mcp_stdio.MCPSession(name, params)`
  with `.call(tool, args)` (runs `initialize`, reconnects once).

## Consequence

- Plan: `docs/DESKTOP_CONTROL_PLAN.md`. One `desktop_control` tool (owner-only,
  dry-run default, side-effect class) over `mcp_stdio.MCPSession` → `node
  desktop/mcp.mjs`; **every** call gated through `approvals.request_approval`
  (`asyncio.to_thread`), one **plan card** per sequence.
- Decisions: Open Skydive-first (Playwright stays career-only); local
  `VALEN_API_URL` so images stay on-device; `exec` in voice unchanged for v1; first
  live scenario is a safe local one; **flag `FREEDA_DESKTOP_CONTROL` default off**;
  the checkout lives at `~/.freeda/open-skydive`, pinned.
- DC0 prereq check (2026-12-16): Node v24.3.0 ✓, git ✓, `mcp` package ✓;
  **Tesseract missing**, checkout absent → the pinned clone is the only external
  install needed.
- **UNKNOWN:** Freefall (the alternative in the source plan) could not be verified —
  web search was unavailable (HTTP 402) and no repo URL was given.
- Highest decision was 0210.