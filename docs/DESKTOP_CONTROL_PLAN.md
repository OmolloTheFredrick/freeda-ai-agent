# Freeda: voice-triggered computer use — unified implementation plan

> **Superseded by `docs/DESKDIVE_PLAN.md` (2026-12-18, decision 0231).** The owner
> chose DeskDive as the desktop-control provider; nothing in this plan was built
> (no `desktop_control_tool.py`, no `FREEDA_DESKTOP_CONTROL` in code). Kept for
> history.

Date: 2026-12-16 (rev 1) · Status: **superseded** (DC0 in progress)
Basis: the owner's request to make voice-triggered computer use seamless, plus the
grounded review of wrapping **Open Skydive** (`Valen-Team/open-skydive`) as a
`BaseTool`.
Companions: `docs/decisions/0211-desktop-control-open-skydive.md`,
`docs/decisions/0212-voice-computer-use.md`, `docs/APP_CONTROL_PLAN.md`,
`docs/CHANGELOG.md`.
Authority: this plan describes a new feature. Where it disagrees with the code, the
code wins; record the finding in `docs/decisions/`.

## 1. Goal

Let the owner get work done on the desktop from a **voice or text** turn — "open
Gmail, click Compose, draft to Andrew" — with one auditable action surface and an
owner approval before anything acts.

## 2. Confirmed decisions (owner, 2026-12-16)

- **Open Skydive-first** for desktop control (it covers desktop + its practice
  canvas). Playwright stays career-only; no general `browser` tool for now.
- **One plan card** for a short sequence, not one card per click.
- **Local Valen endpoint** (`VALEN_API_URL`), so screen images do not leave the Mac.
- **`exec` in voice stays as-is** for v1 (revisit later).
- **First live scenario:** a safe local one (open a text app, type a line), not the
  Gmail flow, so the first live run cannot email anyone.
- **Install location:** `~/.freeda/open-skydive`, **pinned** to a commit/tag.

## 3. What already exists (grounded)

- Voice reaches the tool pipeline today: phone `audio.transcribe` →
  `chat.send` → `run_turn` (`mobile_bridge.py:2001`, `:2214`, `:2058`); a voice
  turn's tools are `combined_tools({"chat","voice"})` = 58 + chat extras
  (`mobile_bridge.py:372`, `context.combined_tools`), and `use_tools` defaults
  True (`local_qwen_client.py:1040`). **No classifier is needed for v1.**
- No computer-use surface: no `pyautogui`, no `computer_use`, no general browser
  tool. `app_tools.AppTool` only lists/opens/focuses/closes. `exec` is a shell
  tool whose `require_approval` defaults off.
- A reusable MCP client exists: `mcp_stdio.MCPSession(name, params)` →
  `.call(tool, args)` (does `initialize`, reconnects once), plus `run_blocking`
  and `flatten`.
- Open Skydive (verified 2026-12-16): Apache-2.0; `desktop/mcp.mjs` is a
  zero-dependency Node stdio MCP server (Node ≥22.12) exposing exactly six tools
  `skydive_observe|locate|decide|annotate|act|stop`; **`skydive_act` is dry-run by
  default** and runs live only with `live:true` + a connected desktop bridge
  (`SKYDIVE_MCP_PORT`/`SKYDIVE_MCP_TOKEN`, 127.0.0.1, Bearer). `locate`/`decide`
  use Valen-Decision (default hosted `https://api.valen-team.workers.dev`).

## 4. Architecture

```
voice/text turn → model (tools attached) → desktop_control tool
   → approvals.request_approval  (asyncio.to_thread, EVERY call)
      → MCPSession.call("skydive_…")  → node desktop/mcp.mjs
         ├─ dry-run (observe/locate/decide/annotate)
         └─ live    (act; needs the desktop bridge + running app)
```

- **Tool:** `desktop_control` (new `desktop_control_tool.py`), `name="desktop_control"`,
  owner-only, dry-run by default, `SIDE_EFFECT_PATTERNS` classified.
- **Gate:** every call goes through `approvals.request_approval` with a `list[dict]`
  of options; one **plan card** for a sequence. Screen-reading calls are gated too.
- **Client:** `mcp_stdio.MCPSession("open-skydive", lambda: StdioServerParameters(
  command="node", args=[.../desktop/mcp.mjs], env={…}))`.
- **Modes:** allowlisted in `context.DEFAULT_MODE_TOOL_NAMES` + `freeda.modes.json`
  for chat and voice (work/terminal already get `*`); never in research/review/
  guest/ambient/code.
- **Flag:** `FREEDA_DESKTOP_CONTROL` **default off** — with it off, no tool, today's
  behaviour unchanged.

## 5. Phases

- **DC0 — Probe (read-only).** Prereqs + surface check; dry-run only; no acting.
  Prereq check 2026-12-16: Node **v24.3.0** ✓, git ✓, `mcp` package ✓; **Tesseract
  missing** (OCR optional); checkout **not present** → needs the pinned clone.
  Acceptance: `tools/list` shows the six tools; a dry-run `observe` (local image,
  no screen capture) and a dry-run `act` validate without executing.
- **DC1 — Gated tool (dry-run only).** `desktop_control_tool.py` + policy class +
  chat/voice allowlist + flag; tests use a **scripted fake MCP server**; flag-off
  regression. Acceptance: dry-run `observe`/`locate` return text; every call hits
  the broker; flag off ⇒ no tool.
- **DC2 — Live path.** `live:true` against the desktop bridge; one plan card;
  `skydive_stop` + `live_turn` stop for abort. Acceptance: the safe local scenario
  runs live only after approval and aborts cleanly.
- **DC3 — Voice polish (optional).** Measure latency; add a fast verb router only if
  it hurts. Optional `desktop` mode; local Valen endpoint wiring.

## 6. Prerequisites and configuration

- Node ≥22.12; a **pinned** Open Skydive checkout (`FREEDA_OPEN_SKYDIVE_DIR`,
  default `~/.freeda/open-skydive`).
- macOS **Screen Recording** permission for `screencapture`; **Tesseract** for OCR.
- Env: `FREEDA_DESKTOP_CONTROL`, `SKYDIVE_MCP_PORT`, `SKYDIVE_MCP_TOKEN`,
  `VALEN_API_URL` (local), `SKYDIVE_OCR_LANG`.

## 7. Risks and mitigations

- **Third-party/supply chain:** pin the commit; Apache-2.0 attribution; run in a
  contained dir.
- **Privacy:** local `VALEN_API_URL`; observe reads the screen → gated; default to
  dry-run.
- **Approval fatigue:** one plan card per sequence.
- **Taint:** screen/OCR/Valen output is untrusted → the run may only propose, never
  commit to memory or self.
- **Tesseract/permissions absent:** OCR and capture degrade to a clear message.

## 8. Open items

- Owner go-ahead to **clone the pinned checkout** into `~/.freeda/open-skydive`
  (the one external install this plan needs).
- Confirm the first live scenario's exact app (e.g. TextEdit/Notes).
