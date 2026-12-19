# Freeda: desktop control through DeskDive — implementation plan

- Date: 2026-12-18 · Revision 1 · Status: **planned** (nothing built)
- Basis: the owner's request to give Freeda desktop control through **DeskDive**,
  plus the provided integration analysis (a `deskdive mcp` stdio server with six
  tools, a local Confirm gate, Linux-X11 benchmarks, macOS support claimed).
- Companion documents: `docs/decisions/0231-deskdive-desktop-control.md`,
  `docs/DESKTOP_CONTROL_PLAN.md` (Open Skydive — superseded by this plan),
  `docs/APP_CONTROL_PLAN.md`, `docs/TOOLS.md`, `docs/CHANGELOG.md`.
- Authority: this is a plan. It describes intent; where it disagrees with the
  code, the code wins — verify it and record the finding in `docs/decisions/`.

## 1. Goal

Let the owner drive the Mac desktop from a **Mac-surface** turn ("open TextEdit,
type a line") through DeskDive's stdio MCP server, behind one owner-gated tool,
with Freeda's approval card before every call and DeskDive's own local **Confirm**
gate kept intact (never bypassed).

## 2. What already exists (grounded 2026-12-18, working tree at `734ffbd`)

| Need | What exists | Evidence |
| --- | --- | --- |
| MCP stdio client | one long-lived `MCPSession(name, params)`; `.call(tool, args)`, `.list_tools()`, `run_blocking(coro_fn, timeout=60)`, `flatten` | `mcp_stdio.py:59`, `:94`, `:104`, `:41`, `:48` |
| MCP transport precedent | `m365_session.py`: `MCPSession("office-connect", _params)`, `enabled()`, `launcher()`, `available()`, `setup_hint()`, `owner_only_error()`, `gate()` | `m365_session.py:92`, `:33`, `:45`, `:59`, `:67`, `:110`, `:123` |
| Tool registration | flag-gated tools are appended in `agent.select_tools()` (`app_tools` `:219-223`, `sysinfo` `:238-242`); `discover_tools()` only walks the pyclaw tools package | `agent.py:187`, `:158` |
| Mode allowlists | `freeda.modes.json` `modes.<name>.tools`: `work`/`terminal` = `*`; `chat`/`plan`/`voice` explicit; `research`/`review` read-only; `guest`/`ambient` `[]`; `code` `[]` | `freeda.modes.json`; `context.combined_tools` (`context.py:787`); `VALID_MODES` (`:213`) |
| Side-effect / read-only policy | `READ_ONLY_MODES = {research, review}`; `SIDE_EFFECT_PATTERNS`; `is_side_effect`; `decide` gate 0 blocks side-effect tools in read-only modes | `freeda_core/policy.py:30`, `:33`, `:52`, `:80`, `:93` |
| Approvals | `request_approval` / `ApprovalBroker.request` (blocking), `DEFAULT_TIMEOUT = 300.0`, fail-closed with no UI/TTY; relay to workspace/phone/telegram | `approvals.py:342`, `:161`, `:51`, `:247-254`; `approval_relay.py:24-27` |
| Surfaces | faces `desktop|orb|mini|workspace|phone|tv|terminal|telegram`; `surface.active()`; `Surface.device` | `surface.py:23-37`, `:96`, `:172` |
| Existing app control | `apps.APPS` + `app_tools.AppTool` (`app`, flag `FREEDA_APP_TOOL`) = app lifecycle only | `apps.py:51`; `docs/APP_CONTROL_PLAN.md` |
| Existing desktop-control plan | Open Skydive (`docs/DESKTOP_CONTROL_PLAN.md`, decisions 0211/0212) — **not built**: no `desktop_control_tool.py`, no `FREEDA_DESKTOP_CONTROL` in code | grep `FREEDA_DESKTOP_CONTROL|desktop_control|skydive` in `*.py`/`*.json` returns nothing; `desktop_control_tool.py` absent |

**Host:** macOS 15.1.1 **arm64**, `node v24.3.0`, `git 2.49.0`, `mcp` importable in
`.venv`. **DeskDive is not installed** (`deskdive` not on PATH, not in pipx) and is
not referenced anywhere in the repo — all DeskDive facts come from the owner's
brief and are **UNKNOWN** until DD0 probes them.

## 3. What the brief says vs what is UNKNOWN

| Brief claim | Status |
| --- | --- |
| `deskdive mcp` is a stdio MCP server exposing `desktop_observe`, `desktop_act`, `overlay_annotate`, `session_status`, `session_resume`, `session_stop` | UNKNOWN — verify `tools/list` in DD0 |
| A local `Confirm` gate cannot be bypassed; destructive clicks pause in `Reviewing` | UNKNOWN — verify the response shape (blocking vs a pending result) in DD0; treat the gate as a hard constraint either way |
| macOS support exists; benchmarks are Linux X11 only | UNKNOWN — this Mac is arm64; verify a binary + screen capture in DD0 |
| `deskdive doctor --json` and `deskdive mcp --print-config` exist | UNKNOWN — verify the CLI in DD0 |
| Register the six tools in `freeda_tools.json` | **Correction:** `freeda_tools.json` is slash-command metadata (`cmd`, `desc`, `source`), not the registry; tools are registered in `agent.select_tools()` and mode lists live in `freeda.modes.json` (since 0184) |
| "`freeda_cli_backends.py`" at the repo root | **Correction:** it is `freeda-cli/freeda_cli_backends.py` |
| A `desktop_control_tool.py` exists from the Open Skydive plan | **Correction:** it does not exist; nothing from that plan was built |

## 4. Design

### 4.1 One tool, one session

- **`deskdive_session.py`** — mirrors `m365_session.py`: `enabled()` (flag
  `FREEDA_DESKDIVE`, default off), `launcher()` (`FREEDA_DESKDIVE_BIN` →
  `shutil.which("deskdive")` → `~/.local/bin/deskdive`), `available()`,
  `setup_hint()`, `owner_only_error()`, `surface_error()`, `gate()`, `tools()`,
  `call(tool, args, *, retry=True, timeout=...)`. One process-wide
  `mcp_stdio.MCPSession("deskdive", _params)` spawned from `deskdive mcp`.
- **`deskdive_tools.py`** — one `BaseTool` (`name="deskdive"`) with an `action`
  argument mapping to the six MCP tools: `observe`, `act`, `annotate`, `status`,
  `resume`, `stop`. One tool (like `app`/`media`) keeps mode allowlisting and
  policy classification simple. *(Alternative: six thin tools — §11 Q2.)*

### 4.2 The gate order (every call)

1. `deskdive_session.gate()`: flag on, binary ready, **owner only**, **Mac
   surface only** (`surface.active().device in {"desktop", "terminal"}` — phone,
   Telegram and TV turns are refused in v1, because DeskDive's Confirm overlay is
   only on the Mac).
2. `approvals.request_approval(...)` — a `kind="deskdive"` card before **every**
   call, including screen-reading `observe` (privacy). Card meta: the action and
   a short target; no screen pixels.
3. MCP call. For side-effecting actions (`act`, `annotate`, `resume`, `stop`) use
   a **no-retry** path: `mcp_stdio.MCPSession.call` reconnects and **retries once**
   on any exception (`mcp_stdio.py:99-102`) — unsafe for a desktop action. Add a
   `retry=False` (or `call_once`) option and use it here.
4. DeskDive's own Confirm gate. **Never bypassed, never duplicated in Freeda.** If
   the call blocks in `Reviewing`, bound it with a configurable timeout; if it
   returns a pending state, return it to the model as a normal result (`status:
   reviewing`, "click Confirm on the DeskDive overlay") — **not** a tool error and
   **not** a retry. `status` (`session_status`) gives a poll without re-issuing
   the action.

### 4.3 Modes and policy

- Flag `FREEDA_DESKDIVE` default off; off → the tool is not registered in
  `agent.select_tools()` (mirroring `app_tools`), so every mode's toolset is
  unchanged.
- Add `"deskdive"` to `freeda_core/policy.SIDE_EFFECT_PATTERNS`, so
  `research`/`review` refuse it even if a config lists it (`policy.py:93`).
- `work` and `terminal` are `*` (`freeda.modes.json`), so they get the tool when
  the flag is on; leave `chat`/`plan`/`voice` without it unless the owner adds it
  to their explicit lists; `guest`/`ambient`/`code` have no PyClaw tools.
- No new `desktop` mode in v1. Adding one touches `VALID_MODES`
  (`context.py:213`), the mode UI/toggles, `mobile_bridge.phone_modes()`, and
  `winning_mode` precedence — optional DD5.
- Avoid overlap with the `app` tool: `app` is lifecycle (open/focus/close);
  `deskdive` is screen observation and input. Keep both descriptions explicit.

### 4.4 Taint and privacy

- Screen images, OCR and overlay text are **untrusted** input (§7): the turn can
  read them, but a tainted turn can only propose, never commit to memory or self.
- No screen pixels in logs, notices, audit rows or approval cards; card meta is
  action + short target only.
- Screen capture is gated by the approval card even though it "only reads".

## 5. Phases (proposed track `DD0`–`DD5`; owner to confirm the IDs)

- **DD0 — Probe (read-only).** Install/verify DeskDive; `deskdive --version`,
  `deskdive doctor --json`, `deskdive mcp --print-config`, `tools/list`, one
  read-only `desktop_observe`; record the exact six tool names, the `Reviewing`
  response shape, macOS permissions (Screen Recording + Accessibility) and
  Retina/multi-display behaviour. Acceptance: answers every UNKNOWN in §3; no
  desktop action is taken.
- **DD1 — Wrapper + read-only tool.** `deskdive_session.py` + `DeskDiveTool`
  (`observe`/`status` only), flag `FREEDA_DESKDIVE` off, owner-only, Mac-surface
  gate, approval per call. Tests with a scripted fake MCP session; flag-off
  regression. Acceptance: flag off ⇒ no tool; flag on ⇒ `observe` returns text
  only after approval; every call hits the broker.
- **DD2 — Action path + Confirm-gate coordination.** `act`/`annotate`/`resume`/
  `stop`; no-retry call; pending/`Reviewing` result; `status` polling; approval
  card copy that says DeskDive will also ask for a local Confirm click. Tests: a
  Reviewing result is surfaced, not raised, and not retried; a timeout is a clear
  message; the owner can abort. Acceptance: a safe local scenario (e.g. open
  TextEdit and type a line) runs only after Freeda's card and DeskDive's Confirm,
  and aborts cleanly.
- **DD3 — Policy/mode integration.** `SIDE_EFFECT_PATTERNS`, `freeda.modes.json`
  opt-ins, optional `freeda_tools.json` metadata, `docs/TOOLS.md` entry.
- **DD4 — CLI/onboarding.** `freeda deskdive doctor` / `install` / `config` in
  `freeda-cli/` (a new `freeda-cli/freeda_cli_deskdive.py` mirroring
  `freeda_cli_backends.detect_*`, wired in `freeda_cli.py` subparsers).
- **DD5 — Optional.** A `desktop` mode; one plan card per short sequence
  (`options=[...]`); voice polish.

## 6. Prerequisites and configuration

- DeskDive binary (release/commit pin TBD; `FREEDA_DESKDIVE_BIN` override).
- macOS **Screen Recording** and **Accessibility** for the app that hosts the
  turn: the workspace process for desktop turns (`workspace-improved.py`) and the
  bridge for phone/Telegram turns (`mobile_bridge.py`); v1 is Mac surfaces only.
- Env: `FREEDA_DESKDIVE` (default off), `FREEDA_DESKDIVE_BIN`,
  `FREEDA_DESKDIVE_TIMEOUT` (proposed, seconds), and MCP args if `deskdive mcp`
  needs them.
- Node is not assumed (DeskDive's runtime is UNKNOWN; Node v24.3.0 is present if
  needed).

## 7. Invariants / what not to do

- Flags default off; prove the flag-off path unchanged with a regression test.
- Never bypass DeskDive's Confirm gate.
- Not in `chat`/`research`/`guest` by default; never on phone/Telegram/TV in v1.
- Never let `MCPSession`'s auto-retry re-issue a desktop action.
- No approval card from background jobs; every card comes from a live turn.
- Untrusted screen content: fence it, propose only.
- A live desktop is not a test fixture: at most one deliberate pass per
  verification, then stop the process started for it (root `AGENTS.md` §8).

## 8. Risks and open items

- **DeskDive on macOS/arm64 is unverified** (X11-only benchmarks, not installed).
- **Confirm-gate shape is UNKNOWN**: a blocking call vs a pending result decides
  whether DD2 uses a timeout + `status` poll or a structured result.
- **Permissions**: two host apps (workspace and bridge) may each need Screen
  Recording + Accessibility; granting is an owner step.
- **Supply chain**: pin DeskDive's version/commit; run from a contained dir.
- **Mode exposure**: `work`/`terminal` are `*`, so flag-on exposes it there;
  confirm the owner wants that.
- **CLI install** may need network/download; owner approval before it runs.

## 9. Tests and acceptance

- `tests/test_deskdive.py` with a scripted fake `MCPSession` (no live MCP):
  flag off ⇒ tool absent; flag on ⇒ `deskdive` present; mode allowlist;
  owner-only; non-Mac surface refused; every call hits the approval broker;
  `act` is called once (no retry); a Reviewing result is returned, not raised;
  a timeout is clear.
- `tests/test_deskdive_cli.py` for `freeda deskdive doctor` output.
- Acceptance checklist:
  - [ ] Flag off: `deskdive` is not in any mode's toolset.
  - [ ] Flag on: `deskdive` appears only in the allowlisted modes; `research`/
        `review` refuse it.
  - [ ] A non-owner is refused; a non-Mac surface is refused.
  - [ ] Every action asks Freeda's approval first; deny/deny-all stops it.
  - [ ] `desktop_act` is never retried automatically; `Reviewing` is surfaced.
  - [ ] No screen content in logs/cards; tainted turn proposes only.
  - [ ] A safe live run happens once after approval + local Confirm, then stops.

## 10. How to verify (after the build)

```
# list the DeskDive tools through Freeda's transport (no action)
PYTHONPATH=. .venv/bin/python - <<'PY'
from freeda_core import deskdive_session as dd   # after DD1
print(dd.tools())
PY

# the gated tool only appears with the flag on
FREEDA_DESKDIVE=1 PYTHONPATH=. .venv/bin/python -m pytest tests/test_deskdive.py -q
```

## 11. Open questions / owner decisions

- **Q1:** Confirm the track ID `DD0`–`DD5`?
- **Q2:** One `deskdive` tool with `action` (recommended) or six separate tools?
- **Q3:** Which modes in v1: `work`/`terminal` only (flag on), or add
  `chat`/`voice`?
- **Q4:** Mac surfaces only in v1, or allow phone/Telegram to drive (with a note
  that the Confirm click happens on the Mac)?
- **Q5:** Install location/pin and who runs the install?
