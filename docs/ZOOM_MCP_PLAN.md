# Freeda — Zoom tool via the `zoom-mcp` MCP server (implementation plan)

- Date: 2026-12-14 · Revision **0.1 (proposal for review)** · Owner: Fred Omollo
- **Status: proposal — nothing built.** `zoom-mcp` is **not installed** here
  (`command -v zoom-mcp` empty on 2026-12-14; no `~/go/bin`/`/usr/local/bin`
  copy), and the first run needs a **one-time browser OAuth** (see §4).
- Basis: the owner's pasted draft (Server-to-Server OAuth + a hand-rolled
  `zoom_tools.py`), and the grounding review of 2026-12-14 against this repo and
  against `zoom-mcp`'s README (`github.com/GoCodeAlone/zoom-mcp`). §2 records
  what the draft gets right and wrong.
- Companion documents: `docs/TOOLS.md` (tool registry and entry template),
  `mcp_stdio.py` (the repo's stdio-MCP session), `m365_session.py` (the closest
  shipped MCP transport), `docs/OFFICE_365_TOOL_PLAN.md` (the sibling track).
- Authority: this plan overrides nothing. Where it disagrees with the code, **the
  code wins** — verify and record the finding.

## 1. Goal

Give Freeda owner-only **read** access to Zoom — upcoming and past meetings,
participants, cloud recordings, transcripts, AI-Companion summaries and chat —
surfaced as a native PyClaw `BaseTool` usable in the acting modes, without
leaking another principal's data and without hand-rolling the MCP transport.

All 15 `zoom-mcp` tools are reads, so this tool needs **no approval cards**; it
needs the **owner-only** gate and the **taint** rules (§5).

## 2. Grounding — the pasted draft, assessed

**Right (verified in this repo):**
- The imports are correct for this repo's own tools:
  `from pyclaw.agents.tools.file_tools import BaseTool` (`email_tool.py:28`,
  `calendar_tools.py:15`, `system_tools.py`) and
  `from pyclaw.agents.types import ToolResult`.
- `ToolResult.text(text, is_error=True)` and
  `async def execute(self, call_id, args) -> ToolResult` are the real API
  (`m365_mail.py`, `system_tools.py`).
- Registering Freeda's own tools explicitly in `agent.select_tools()` is the
  real pattern (`agent.py:186`; `agent.py:240-242` appends a flagged tool).
- One long-lived server process reused per call is the right instinct — it is
  what `mcp_stdio.MCPSession` already does.
- The 15-tool list and the scope list match `zoom-mcp`'s README exactly.

**Wrong or unsafe as written:**
1. **Wrong auth model.** `zoom-mcp` is a **User-managed OAuth** app, not
   Server-to-Server OAuth: first run opens `http://127.0.0.1:8765/setup`, you
   paste the client ID/secret and authorize, and the access+refresh tokens go to
   the **OS keychain** (service `zoom-mcp`). There is no Account ID and **no
   browser-less path**. The draft's "you will not be prompted to log in via a
   browser" is false.
2. **The `.env` values are not a loader.** `zoom-mcp` does **not** read
   `FREEDA_ZOOM_CLIENT_ID` / `FREEDA_ZOOM_CLIENT_SECRET` (both present in `.env`,
   names only). Those strings are pasted into the browser setup once; the server
   then uses the keychain. Do not assume env injection works.
3. **No `office_tools.py`.** That file does not exist; it is only *proposed*
   (`docs/OFFICE_365_TOOL_PLAN.md`). The shipped MCP pattern is
   `mcp_stdio.MCPSession` (`mcp_stdio.py:59-112`) used by
   `m365_session.py:92`.
4. **Hand-rolled JSON-RPC skips the MCP handshake.** Sending `tools/call` without
   `initialize` / `notifications/initialized` will fail. `mcp_stdio._connect`
   does `stdio_client` → `ClientSession` → `session.initialize()`
   (`mcp_stdio.py:70-80`).
5. **A single `readline()` is not the reply.** Notifications and log frames
   desync it; the SDK handles framing and id-correlation.
6. **Blocking I/O inside `async def execute`.** The draft's `mcp.call(...)` blocks
   the turn loop. Run it through `mcp_stdio.run_blocking` (a dedicated loop
   thread) or `asyncio.to_thread`, as `m365_mail.py` does.
7. **Wrong CLI.** Run **`zoom-mcp` bare** (stdio starts by default); the config
   commands are `zoom-mcp config show` / `zoom-mcp config reset`. There is no
   `serve` subcommand.
8. **No flag, no owner gate, no readiness hint.** The repo registers private-data
   tools only when a **default-off flag** is on (AGENTS invariant; `agent.py:240`
   for `FREEDA_SYSTEM_TOOL`), and gates M365 to the **owner**
   (`m365_session.owner_only_error`, `m365_session.py:110-120`).
9. **Wrong arg shape / response handling.** Repo tools take `action` + flat
   named args (`email_tool`, `calendar_tools`); the draft nests everything under
   `params` and does not unwrap Zoom's `{ok:false,error:{code,message,retry_after}}`
   payload or MCP `isError`.
10. **No tests / no fake.** AGENTS §8 wants a **scripted fake** subprocess backend,
    not a live call, plus a flag-off regression test.
11. **Vocabulary.** The draft says "Cora"; this repo's assistant is **Freeda**.

## 3. The in-repo pattern to copy

`mcp_stdio.py` + `m365_session.py`, not a new transport:
- `mcp_stdio.MCPSession(name, params)` — one `stdio_client` + `ClientSession` per
  process, `initialize()`, reconnect-once on a wedged session, `call`,
  `list_tools`, `close`; `run_blocking(coro, timeout)` and `flatten(result)`.
- `m365_session.py` wraps it: a module-level `_SESSION`, `call`/`call_text`/
  `tools`, plus `enabled()` (flag), `available()` (binary/keyfile),
  `setup_hint()`, `owner_only_error()`, `gate()`.

## 4. Prerequisites

**Before any build:**
- Install the binary: `go install github.com/GoCodeAlone/zoom-mcp/cmd/zoom-mcp@latest`
  (lands in `$(go env GOPATH)/bin`, usually `~/go/bin/zoom-mcp`), or a release
  binary. It is **not installed** here.
- Create a Zoom **General app → User-managed app** in the Marketplace, redirect
  URI `http://127.0.0.1:8765/oauth/callback`, and add the 15 scopes the README
  lists (same set as the draft).
- **Run the one-time setup** (`zoom-mcp`), which opens
  `http://127.0.0.1:8765/setup`; paste the client ID/secret and authorize. This
  is a **live, owner-only step** and cannot be automated.

**What the plan consumes:**
- Behaviour: 15 read tools (`get_me`, `list_meetings`, `get_meeting`,
  `get_past_meeting`, `list_past_meeting_instances`,
  `list_past_meeting_participants`, `list_recordings`,
  `get_meeting_recordings`, `get_transcript`, `get_meeting_summary`,
  `list_meeting_summaries`, `list_chat_channels`, `get_chat_channel`,
  `list_chat_messages`, `get_chat_message`), paginated where the README says so.
- Return shape: `{ok:true,data}` or `{ok:false,error:{code,message,retry_after}}`;
  codes include `not_authenticated`, `scope_missing`, `not_found`,
  `rate_limited`, `transcript_unavailable`, `ai_companion_unavailable`,
  `zoom_error`.
- **UNKNOWN — verify before building:** whether this account can create a
  User-managed app with those scopes; whether cloud recording/transcripts and AI
  Companion are enabled on the plan; whether the first call (unauthenticated)
  opens a browser as a side effect; and the exact `config show` output we can
  probe for readiness.

## 5. Design

- **Flag:** `FREEDA_ZOOM`, default **off**. When off the tool is not registered
  at all (the `system_tools` / `career` / `app_tools` pattern, `agent.py:240`).
- **Binary:** resolve with `FREEDA_ZOOM_BIN` → `shutil.which("zoom-mcp")` →
  `~/go/bin/zoom-mcp` (mirror `m365_session.launcher()`).
- **Session (`zoom_session.py`):** a module-level
  `mcp_stdio.MCPSession("zoom-mcp", _params)` where `_params()` returns
  `StdioServerParameters(command=<binary>, args=[])`; `call`/`call_text`/`tools`;
  `enabled()`, `available()` (binary, plus an optional cached
  `zoom-mcp config show` probe for credentials), `setup_hint()`,
  `owner_only_error()` (via `freeda_core.access`), `gate()`.
- **Tool (`zoom_tools.py`):** `ZoomTool(BaseTool)`, `name = "zoom"`; `action` is
  an enum of the 15 real tool names + flat named args; `execute` runs the call
  through `asyncio.to_thread`; unwrap `{ok:false,error}` into a readable error,
  and map `not_authenticated` to the setup hint. Read-only: it matches no
  `freeda_core.policy.is_side_effect` pattern, so **no approval card**
  (`system_tools.py` is the model).
- **Principal / taint:** **owner only** — Zoom exposes private meetings,
  transcripts and chat; refuse any other principal. Zoom content is external:
  it marks the turn **tainted**, so a tainted run may propose but cannot commit
  to memory or self (`freeda_core/extract.py`).
- **Modes:** add `zoom` to the chosen `MODE_TOOL_NAMES` entries (`context.py`).
  Proposal: `work` (and `plan`). Because it is read-only it *may* also pass the
  `research`/`review` gate — owner's call. **Not** `code` (PyClaw tools are not
  passed there), nor `guest`/`ambient`.
- **Session sharing:** one process-wide session is fine only because the tool is
  **owner-only**; never share it across principals.

## 6. Files to change

| File | Change |
| --- | --- |
| `zoom_session.py` *(new)* | `mcp_stdio.MCPSession` wrapper + flag/readiness/owner gate |
| `zoom_tools.py` *(new)* | `ZoomTool(BaseTool)`, `action` enum, error unwrapping |
| `agent.py` | import `ZoomTool`; `if zoom.enabled(): ordered.append(ZoomTool())` (`agent.py:240` style) |
| `context.py` | add `zoom` to the chosen `MODE_TOOL_NAMES` modes |
| `docs/TOOLS.md` | the tool entry (§7) |
| `tests/test_zoom_tools.py` *(new)* | a scripted fake MCP session |

## 7. `docs/TOOLS.md` entry (draft)

```
### 2026-12-DD — `zoom` [status: planned]
- What it does: read Zoom meetings, participants, recordings, transcripts,
  AI-Companion summaries and chat via the zoom-mcp server.
- How it is wired: zoom_session.py holds one mcp_stdio.MCPSession; ZoomTool
  registers in agent.py behind FREEDA_ZOOM (default off).
- Gate: read-only, no approval card; owner-only; results are tainted.
- Principal: owner only.
- Modes: work (and plan); not code/guest/ambient.
- Tests: scripted fake MCP session (no live call); flag-off unchanged.
- UNKNOWN: Zoom plan/recording/summary availability; first-run OAuth side effect.
```

## 8. Tests (planned)

A scripted fake MCP session (no live `zoom-mcp`):
- a read action passes through and its text is returned;
- `{ok:false,error}` is surfaced as a readable `is_error` result, and
  `not_authenticated` names the setup step;
- non-owner is refused;
- flag off → the tool is **not registered** (`agent.select_tools` names);
- a wedged session reconnects once (the `mcp_stdio` behaviour);
- no live call, per AGENTS §8.

## 9. Phases

- **Z1** — `zoom_session.py` + `zoom_tools.py`; imports clean; fake session test.
- **Z2** — register behind `FREEDA_ZOOM`; add `zoom` to the chosen modes; tests.
- **Z3** — `docs/TOOLS.md` entry + decision record + CHANGELOG (shipped).
- **Z4** — **live**: owner installs the binary, runs the one-time OAuth, then one
  read (`list_meetings`) with the flag on; confirm owner-only and taint.

## 10. Open decisions (owner)

1. One `zoom` tool with an `action` enum, or 15 separate tools?
2. Which modes: `work` only, `work`+`plan`, or also `research`/`review`?
3. Keep `FREEDA_ZOOM_CLIENT_ID/SECRET` in `.env` (reference only), or remove them
   since `zoom-mcp` uses the keychain?
4. Flag name `FREEDA_ZOOM` (proposed) vs `FREEDA_ZOOM_TOOL`.
5. Transcripts and chat are sensitive: gate any subset behind a second flag?
6. Later: surface Zoom meetings in the Home calendar / a Home widget?

## 11. Risks and UNKNOWNs

- **`zoom-mcp` is a small, young project** (GoCodeAlone/zoom-mcp, MIT, ~17
  commits). Treat the binary as a supply-chain dependency; pin a version.
- **Interactive OAuth** is unavoidable; a headless/hosted Freeda cannot run
  Zoom until the keychain exists.
- **Zoom plan limits:** `get_transcript` needs a **cloud-recorded** meeting;
  `get_meeting_summary` needs AI Companion and a plan that has it.
- **First call may open a browser** when unauthenticated — a live side effect;
  verify and prefer to require setup before enabling the tool.
- **Cross-principal leakage** if the session were shared — mitigated by owner-only.
- **Token residency:** keychain, outside `$FREEDA_HOME`; note it as a privacy
  decision, not just config.

## 12. How to verify (planned)

```
command -v zoom-mcp                                              # installed?
zoom-mcp config show                                             # creds configured? (redacted)
PYTHONPATH=. .venv/bin/python -c "import zoom_session, zoom_tools"  # imports
PYTHONPATH=. .venv/bin/python -m pytest tests/test_zoom_tools.py -q
```
Then with `FREEDA_ZOOM=1` after the one-time setup: ask for upcoming meetings;
a read returns data, a non-owner is refused, and a `not_authenticated` result
names the setup step. AGENTS §2: after code changes, restart the mobile bridge;
the desktop workspace is the owner's restart.

## 13. What this is not

Not a write integration (Zoom recording/meeting mutations are out of scope; the
server exposes none). Not a replacement for the calendar tool. Not available in
Code mode (PyClaw tools are not passed there), and not for non-owner principals.