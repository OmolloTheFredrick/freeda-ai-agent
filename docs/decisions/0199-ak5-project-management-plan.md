# 0199: AK5 as Freeda's internal project-management tool — plan grounded and corrected

- Date: 2026-12-16
- Status: accepted
- Source: owner asked that a draft AK5 integration plan be examined, corrected,
  grounded and written to `docs/AK5_PROJECT_MANAGEMENT_PLAN.md`; AK5 v2 documentation
  (PyPI `ak5` 2.0.3, `fritzprix/ak5` README and `docs/MANUAL.md`); the repository at
  `2f9b5d3` (`main`).

## Question

Is the owner's draft ("AK5 as Cora's Internal Project Management Tool", 2026-12-16)
sound, and does every file, command, flag and gate it names actually exist — in AK5
and in this repository?

## Finding

- **AK5 is real and current.** PyPI `ak5` **2.0.3**, Apache-2.0, repo
  `fritzprix/ak5`. Server: `pip install 'ak5[server]'`; zero-config local start is
  `ak5 up` (API + dashboard + daemon + `me`/`triage`/`worker`/`gatekeeper` profiles on
  `http://127.0.0.1:8000`); guarded start is `ak5 serve --ui`. Stages:
  `inbox → backlog → in_progress → agent_review → human_review → done` (+
  `postmortem_pending`); pull loop `ak5 next → claim → submit` on a 5-minute lease;
  exit codes 0/2/3/4/5/6/7/8/9; events `WORK_AVAILABLE`, `HUMAN_ACTION_REQUIRED`.
- **Naming.** The draft says "Cora". The assistant is **Freeda**; the rename is
  resolved — `docs/FREEDA_IDEAS_MASTER.md:519` (2026-12-02): stay "Freeda" everywhere
  and do not rename to "Cora" until the owner says so.
- **The draft's commands and MCP surface are wrong.** `ak5 web` is a deprecated alias
  for `serve --ui`; the MCP adapter is **stdio** (`uvx --from 'ak5[mcp]' ak5 mcp`), not
  an SSE endpoint `/mcp/sse`; it exposes **agent verbs** only, so the draft's tool
  names (`ak5_delegate_subtask`, `ak5_get_ticket_context`, `ak5_update_ticket_status`,
  `ak5_report_block`, `ak5_list_available_agents`, `ak5_list_boards`) are invented. The
  real verbs are the CLI's.
- **The gate is narrower than the draft says.** The gatekeeper verdict
  (`agent_review → human_review`) is an agent verb; only the **human** verdict
  (`human_review → done`) needs the `human` role. Freeda must never hold the `human`
  role and the tool must not expose the human verdict.
- **Repo references.** `office_tools.py` does not exist (planned,
  `docs/OFFICE_365_TOOL_PLAN.md:218`); `context.py` and `surface.py` are at the repo
  root (`surface.py:185`, `current_mode`). Real precedents: the stdio MCP client
  `mcp_stdio.py:59` (`MCPSession`) and the CLI-subprocess pattern (`exa_tool.py` via
  `mcporter`, `career_tools.py`). A new mode is added to `DEFAULT_MODE_TOOL_NAMES`
  (`context.py:45`), `DEFAULT_MODE_LABELS` (`:189`) and `DEFAULT_MODE_TIERS` (`:223`);
  the tool joins `SIDE_EFFECT_PATTERNS` (`freeda_core/policy.py:33`); the approval card
  is `approvals.request_approval` (`approvals.py:337`, broker 55/116, fail-closed); the
  daily loop mirrors `_reflection_loop` (`mobile_bridge.py:1711`) and notifies through
  `recent_notices.emit` (`recent_notices.py:257`).
- **Draft gaps.** No tier for the mode, no side-effect class for the tool, no
  owner-only guard, no flag-off regression; the daily loop must not open an approval
  card (root `AGENTS.md` §7, "jobs propose; they do not ask").

## Consequence

- Ship `docs/AK5_PROJECT_MANAGEMENT_PLAN.md` as the grounded, corrected plan (track
  **AK**, phases AK0–AK5). Status is tracked in `docs/IMPLEMENTATION_PLAN.md` under
  AK; the plan is `planned` and ships behind `FREEDA_AK5` (default off).
- The `ak5` tool is recorded in `docs/TOOLS.md`; a `docs/CHANGELOG.md` entry records
  this docs change.
- **UNKNOWN carried:** the exact `/api/v1` board-ticket and event-stream payloads; and
  the CLI-vs-MCP transport choice (AK5's documented path is the CLI). Highest decision
  was 0198.
