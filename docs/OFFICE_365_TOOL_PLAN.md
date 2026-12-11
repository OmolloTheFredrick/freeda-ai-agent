# Freeda — Microsoft 365 tool via `office-connect` MCP (implementation plan)

- Date: 2026-12-11 · Revision **0.1 (proposal for review)** · Owner: Fred Omollo
- **Status: not built.** The prerequisite, an `office-connect` MCP server, is **not installed here and not verified** (see §4).
- Basis: a pasted draft that spawns `office-connect` as a PyClaw `BaseTool`; §2 assesses it against the repo.
- Companion documents: `docs/TOOLS.md` (the tool registry and entry template), `freeda_memory.py` (the repo's own stdio-MCP-as-BaseTool pattern).
- Authority: this plan overrides nothing. Where it disagrees with the code, **the code wins** — verify and record.

## 1. Goal
Give Freeda read/act access to Microsoft 365 (Mail, Calendar, Files) through the `office-connect` MCP server, surfaced as a native PyClaw `BaseTool` usable in the acting modes — with the same **approval gate** and **principal isolation** as every other side-effecting tool (`email_tool`, `gmail_tool`).

## 2. Grounding — what the pasted draft gets right, and what it gets wrong
**Right (verified in this repo):**
- The imports are correct: `from pyclaw.agents.tools.file_tools import BaseTool` and `from pyclaw.agents.types import ToolResult` (used by `email_tool.py`, `gmail_tool.py`, `freeda_memory.py`).
- `ToolResult.text(text, is_error=False)` is the real API (`.venv/.../pyclaw/agents/types.py:43`).
- `async def execute(self, tool_call_id, arguments) -> ToolResult` is the real signature (`.venv/.../pyclaw/agents/tools/file_tools.py:68`); a `name` / `description` / `parameters` class surface is the repo's convention.
- Registering Freeda's own tools explicitly in `agent.py` is the real pattern (`agent.py:210`, `agent.py:243`).
- The instinct to wrap it as a `BaseTool` rather than only an `opencode.json` MCP entry is sound for acting-mode use; mode availability comes from `context.py` `MODE_TOOL_NAMES` (`agent.py:322`).

**Wrong or unsafe as written:**
1. **Hand-rolled JSON-RPC with no MCP handshake.** It sends `tools/call` without `initialize` / `notifications/initialized`. The repo already does this correctly with the official SDK — reuse `freeda_memory.py`, do not hand-roll.
2. **One line read assumed to be the reply.** JSON-RPC **notifications** (no `id`) would desync it, and it never matches `id`. The SDK handles framing and correlation.
3. **`stderr=subprocess.PIPE` never read** — a talkative server fills the pipe and the tool **deadlocks**.
4. **No `tools/list` discovery.** The model gets a free-text `action` with guessed names (`o365_list_mail`). Discover the real names (or ship a curated map).
5. **Blocking `readline()` on a turn thread, no timeout.** `freeda_memory.py` runs the session on its own event loop with `future.result(timeout=60)`.
6. **No approval gate.** As written the model could `send_mail` directly. The repo's invariant is that side effects go through `approvals.py` cards (`email_tool`/`gmail_tool` do this). `office-connect`'s own "permission tier" is external and **UNKNOWN** — it must not be the only gate.
7. **Wrong paths.** `~/.freeda/venv/bin/office-connect` does not exist; this repo's venv is `.venv/`, and `office-connect` is not on `PATH` (checked 2026-12-11).
8. **Principal isolation.** A process-wide singleton session shared by all principals leaks across users. Gate M365 to the owner (`freeda_core/access.py`).
9. **Vocabulary.** The draft says "Cora"; this repo's assistant is **Freeda**.

## 3. The in-repo pattern to copy
`freeda_memory.py` is a working stdio-MCP-as-BaseTool wrapper: one background event loop (`_MCPLoop`), one long-lived `ClientSession` (`_MemorySession`) via `mcp` `stdio_client`, reconnect-once on a wedged session, `_run_blocking(coro, timeout=60)`, and `_flatten(result)` for the text blocks. Use it verbatim as the session layer for `office-connect`. (`mcp` is already installed; it is the SDK `freeda_memory` imports.)

## 4. Prerequisites — verify before any code (all UNKNOWN today)
1. **`office-connect` exists and is installable**, and its real stdio entry point (the draft assumes `office-connect serve`).
2. **Its MCP tool names and argument schemas** (`tools/list`).
3. **Its permission-tier behaviour and flags** (the draft says `--permission-level drafts|all`).
4. **Auth:** the Entra ID app registration (public client, device-code flow) and **where it stores the token** (the draft says `~/.config/office-connect/token.json` — outside `$FREEDA_HOME`; a residency/privacy note).
5. **Which identity it authenticates as** — a tenant user, not necessarily the owner; this drives principal isolation.

Until 1–5 are confirmed, this plan is a proposal, not a build.

## 5. Design
- **Flag:** `FREEDA_OFFICE_365`, default **off**. The tool is not registered at all when off (the `career`/`app_tools` pattern in `agent.py`).
- **Module `office_tools.py`:** `OfficeTool(BaseTool)`, `name = "office_365"`.
  - `action` — a **real** MCP tool name (from `tools/list`); `arguments` — the MCP args. Consider splitting **read** and **write** into two tools so the read tool is never approval-gated.
- **Session:** reuse `freeda_memory._MCPLoop` / `_MemorySession`; spawn `office-connect` through the SDK. One session per process, owner-only.
- **Approvals:** every write (send mail, create/update event, upload) runs **inside an `approvals.py` card** before the MCP call; reads go direct. Do **not** rely on the office-connect tier alone.
- **Principal:** owner only; refuse for any other principal.
- **Mode:** add the tool name to the relevant entries of `context.py` `MODE_TOOL_NAMES` (at least `work`; **not** `code`, which runs on OpenCode).
- **Taint:** M365 content is external → mark the turn tainted so it cannot commit to memory or self.

## 6. Files to change
| File | Change |
| --- | --- |
| `office_tools.py` *(new)* | the `OfficeTool` (session + `tools/call`, approvals on writes) |
| `agent.py` | register behind `FREEDA_OFFICE_365`; import the tool |
| `context.py` | add the tool name to the chosen `MODE_TOOL_NAMES` modes |
| `docs/TOOLS.md` | the tool entry (§7 below) |
| `tests/test_office_tools.py` *(new)* | a scripted fake MCP session |

## 7. `docs/TOOLS.md` entry (draft)
```
### 2026-12-11 — `office_365` [status: planned]
- What it does: read/act on Microsoft 365 (Mail, Calendar, Files) via the
  office-connect MCP server.
- How it is wired: a BaseTool that holds one office-connect ClientSession, copied
  from freeda_memory.py; registered in agent.py behind FREEDA_OFFICE_365.
- Gate: every write runs inside an approvals.py card; reads are immediate.
- Principal: owner only.
- Modes: work (and any others the owner chooses); not code.
- Tests: scripted fake MCP session (no live call).
- UNKNOWN: office-connect's existence, tool names, tiers, auth and token path.
```

## 8. Tests (planned)
- A scripted fake MCP session: a read action passes through; a write action is **refused without an approval** and runs only when approved; non-owner refused; flag off → the tool is not registered; a wedged session reconnects once.
- No live `office-connect` call in the suite.

## 9. Open decisions (owner)
1. **One tool or two** (read vs write)?
2. **Which modes** get `office_365` (work only? plan?)?
3. **Tier:** keep office-connect on `drafts` with approvals on top, or `all` with approvals on top?
4. **Token location:** must the token live under `$FREEDA_HOME` (residency), or is `~/.config/office-connect/` acceptable?
5. **Scope:** Mail + Calendar only, or Files too?
6. **Flag name:** `FREEDA_OFFICE_365` (proposed).

## 10. Risks and UNKNOWNs
- **`office-connect` is external and unverified** — existence, entry point, tool surface, tiers, auth and token path are all UNKNOWN (§4).
- **Token outside `$FREEDA_HOME`** — a residency/privacy question, not just configuration.
- **Entra admin consent** may be required for some Graph scopes.
- **Cross-principal leakage** if the session is shared; the owner-only gate is mandatory.
- **Deadlock/timeout** — avoided by the SDK + `_run_blocking(timeout)` pattern.

## 11. How to verify (planned)
```
PYTHONPATH=. .venv/bin/python -c "import office_tools"           # imports cleanly
PYTHONPATH=. .venv/bin/python -m pytest tests/test_office_tools.py -q
```
Then, with `FREEDA_OFFICE_365=1`: a read action returns mail; a write action raises an approval card and does nothing until approved. Restart the mobile bridge (it loads `agent.py`).

## 12. What this is not
Not a client-facing Graph integration (a separate track). It is not a change to the `email`/`gmail` tools, and it does not run in Code mode.
