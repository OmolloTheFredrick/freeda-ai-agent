# AK5 as Freeda's internal project-management tool (an extension of `task_planner`)

- Status: **planned** (draft for owner review). Status lives only in
  `docs/IMPLEMENTATION_PLAN.md` (track **AK**).
- Date / revision: 2026-12-16, r2 — **r1 delivered AK5 as a standalone `ak5` tool
  plus a new `pm` mode; r2 folds the whole surface into the existing `task_planner`
  tool**, per the owner (2026-12-16).
- Owner: Fred
- Basis: the owner's draft, "Implementation Plan: AK5 as Cora's Internal Project
  Management Tool" (2026-12-16), examined, corrected and grounded here; the owner's
  r2 direction to make this an extension of `task_planner`; AK5's own v2 documentation
  (PyPI `ak5` 2.0.3, the `fritzprix/ak5` README and its `docs/MANUAL.md`); and the
  repository at commit `2f9b5d3` (`main`).
- Companion documents: root `AGENTS.md` (working rules, §7 invariants, §9 vocabulary),
  `docs/AGENTS.md` (document rules), `docs/IMPLEMENTATION_PLAN.md` (track AK entry),
  `docs/TOOLS.md` (the `task_planner` entry), `docs/TASK_PLANNER_PLAN.md` (the store
  this extends), `docs/decisions/0199-ak5-project-management-plan.md`, `docs/CHANGELOG.md`.
- Authority: none over other documents. Where this plan and the code disagree, the
  code wins; record the finding in `docs/decisions/` and mark the deviation here.

## 1. What this is

AK5 gives Freeda her **own internal board**: work that an agent pulls
(`next → claim → work → submit`) and that only a person signs off. It is a
self-management surface, not a Jira replacement and not a second approval system —
the human approval still runs through Freeda's own `approvals.py` broker.

**It is delivered by extending `task_planner`, not by adding a tool.** The owner's
`task_planner` tool (`task_planner_tools.TaskPlannerTool` over `freeda_core/tasks.py`)
already owns the owner's goals and tasks and renders them in the Home tasks widget.
AK5 work joins it: the tool gains board actions, and a task can point at a ticket.
Consequences of that choice, all verified below:

- **No new tool** and **no new mode** — `task_planner` is already registered
  (`freeda_tools.json`), already owner-only, and already carried by chat, plan and
  voice (`freeda.modes.json`) plus work and terminal (all tools).
- **No new side-effect class** — `task_planner` is already in
  `SIDE_EFFECT_PATTERNS` (`freeda_core/policy.py:42`), so board mutations are already
  barred from the read-only `research`/`review` modes and from tool-less ones.
- **The flag-off path is the existing tool.** With `FREEDA_AK5=0`, `task_planner`
  behaves exactly as today; the new actions are refused with an "off" hint.

One naming correction applies throughout, and the draft gets it wrong:

- The draft calls the assistant **Cora**. This repository's assistant is **Freeda**,
  and that is settled: `docs/FREEDA_IDEAS_MASTER.md:519` — *"Naming. Resolved
  (2026-12-02). The assistant stays 'Freeda' everywhere for now. The Cora AI rebrand
  happens later, and only when the owner says so. Do not rename code, docs, prompts
  or UI to 'Cora' until then."* `Cora` is only the public marketing name
  (`website/index.html:6`). This plan uses **Freeda**, exactly as
  `docs/OFFICE_365_TOOL_PLAN.md:29`, `docs/CAREER_AGENT_PLAN.md:98` and
  `docs/VISION_TOOL_PLAN.md:28` already do for their drafts.

Two data sets stay distinct: the **local store** (`freeda_core/tasks.py`, the owner's
`me`/`freeda` to-dos) and the **AK5 board** (the agent work queue). They are linked by
an optional `ticket` field on a task, never merged; a board ticket is not silently
written into the owner's task list.

## 2. What AK5 is (verified 2026-12-16)

AK5 — *Agent Kanban* — is real and current. Verified from the PyPI JSON metadata
(`https://pypi.org/pypi/ak5/json`) and the project README / `docs/MANUAL.md`:

| Fact | Value |
| --- | --- |
| Package / version | PyPI `ak5` **2.0.3** (latest release), Apache-2.0, repo `fritzprix/ak5` |
| Install | `pip install ak5` (CLI + daemon); `pip install 'ak5[server]'` (+ FastAPI server, dashboard); `pip install 'ak5[mcp]'` (optional MCP adapter) |
| Local start | `ak5 up` — API + web dashboard + client daemon + profiles (`me`, `triage`, `worker`, `gatekeeper`) on `http://127.0.0.1:8000`, zero config |
| Guarded start | `ak5 serve --ui` (local owner password `AK5_AUTH_PASSWORD`, or OIDC); zero-install `uvx --from 'ak5[server]' ak5 serve --ui` |
| Data dir | OS app-data dir (macOS `~/Library/Application Support/ak5/`); `AK5_DATA_DIR` overrides |
| API | REST under `/api/v1`; OpenAPI at `/docs`; `/healthz`, `/readyz`; dashboard |
| Stages (v2) | `inbox → backlog → in_progress → agent_review → human_review → done`, plus `postmortem_pending` |
| Roles | `human`, `triage`, `worker`, `gatekeeper` — token-derived; a forbidden verb is refused (exit 4) |
| Pull loop | `ak5 next` → `ak5 ticket claim` (5-minute lease, `heartbeat`/`release`) → work → `ak5 ticket submit` |
| Boards | created from templates (`default`, `coding`, `research`); `proj-core-engine` (template `default`) is created on first start |
| Exit codes | 0 ok · 2 usage · 3 conflict/retry · 4 forbidden/invalid transition · 5 blocked · 6 no work · 7 version mismatch · 8 login required · 9 daemon unavailable |
| Events | `WORK_AVAILABLE`, `HUMAN_ACTION_REQUIRED`; `ak5 subscribe add … --exec …` wakes a harness; `ak5 events watch` / `ak5 board <id> --watch` (blocking; refused to agents) |
| MCP | **optional**. The adapter is a **stdio** MCP server (`uvx --from 'ak5[mcp]' ak5 mcp`) exposing **agent verbs only**; the server can also mount `/mcp` with `AK5_ENABLE_MCP=1`. AK5's docs: *"the CLI remains the documented path."* |

The draft's premise — an agent-orchestrated Kanban with a human final veto — matches
AK5 2.x. Most of its wiring detail does not (see §3).

## 3. Corrections to the draft

Every row was checked against the sources above or the repo at `2f9b5d3`.

| The draft says | Grounded reality |
| --- | --- |
| "Cora" throughout | **Freeda** (decision 2026-12-02, `docs/FREEDA_IDEAS_MASTER.md:519`). |
| A new `ak5` tool and a new `pm` mode | **Extend `task_planner`** (owner, 2026-12-16). No new tool, no new mode: it is already registered, already owner-only, already in `SIDE_EFFECT_PATTERNS` (`freeda_core/policy.py:42`) and already in chat/plan/voice (`freeda.modes.json`). |
| `uvx ak5 web` to start the server | `ak5 up` (zero-config) or `uvx --from 'ak5[server]' ak5 serve --ui`. `ak5 web` is a **deprecated alias** for `serve --ui`, not the documented start. |
| Server exposes MCP SSE at `/mcp/sse` | The adapter is **stdio** (`ak5 mcp`); the server can mount `/mcp` only with `AK5_ENABLE_MCP=1` and the `mcp` extra. No `/mcp/sse` path is documented. |
| "18 MCP tools", incl. `ak5_delegate_subtask`, `ak5_get_ticket_context`, `ak5_update_ticket_status`, `ak5_report_block`, `ak5_list_available_agents`, `ak5_list_boards` | The MCP adapter exposes **agent verbs** only, named `ak5_next`, `ak5_ticket_claim`, `ak5_ticket_submit`, `ak5_ticket_route`, `ak5_ticket_verdict`, `ak5_ticket_postmortem`, `ak5_ticket_block`, … The draft's names are invented. The real verbs are the CLI's. |
| "AK5's `verdict` is human-only; Cora cannot call it" | Imprecise. A **gatekeeper** agent runs the agent verdict (`agent_review → human_review`). Only the **human** verdict (`human_review → done`) needs the `human` role. **Freeda must never hold the `human` role**, and `task_planner` must not expose the human verdict. |
| `ak5 ticket verdict --approve` is the only path to `Done` for the human | Correct in outcome; in v2 the human verdict runs from the CLI **or the dashboard** (`ticket verdict` / web UI), and a rejection goes to `postmortem_pending`, not straight to backlog. |
| "Follow `office_tools.py`" | `office_tools.py` does **not** exist (it is planned in `docs/OFFICE_365_TOOL_PLAN.md:218`). The real precedents are the stdio MCP client `mcp_stdio.py` (`MCPSession`, `mcp_stdio.py:59`) and the CLI-subprocess pattern (`exa_tool.py` via `mcporter`, `career_tools.py`). |
| `freeda_core/context.py`, `freeda_core/surface.py` | They are at the repo root: `context.py`, `surface.py`. A new mode is unnecessary in r2, but if one is ever added it goes in `DEFAULT_MODE_TOOL_NAMES`/`DEFAULT_MODE_LABELS`/`DEFAULT_MODE_TIERS` (`context.py:45/189/223`). |
| `MODE_LABELS["pm"] = "Cora · project management"` | Moot in r2 — no `pm` mode. |
| `ak5 login --agent cora --role worker --caps py,research` | `ak5 login --agent freeda --role worker --caps py,research` (device grant approved in the browser). |
| `http://…/api/v1/boards/<id>/tickets`, `/api/v1/events/stream` | Plausible under `/api/v1` (the manual names `/events/stream`), but the exact shapes are **UNKNOWN** — read them from the manual/spec before Phase AK2. |
| The new mode registration, side-effect class, tier and owner-only guard | Not needed in r2: `task_planner` is already owner-only (`freeda_core/tasks.py` `_owner_only`) and already side-effect-classed (`freeda_core/policy.py:42`). The remaining must-adds are the flag gate on the new actions and the flag-off regression. |

## 4. Repo-side design

### 4.1 Extending `task_planner` — the store (`freeda_core/tasks.py`)

- Add an optional **`ticket`** string to a task (`add`, `edit`), a cleaned AK5 ticket
  id (`TK-001`). This is the only local-store change; nothing is fetched from AK5 to
  write it. `items`/`groups`/`summary` stay as they are (a `ticket` rides along).
- Actions keep the store's shape: one owner-only JSON file
  (`<home>/principals/owner/tasks.json`, `FREEDA_TASKS_PATH`).

### 4.2 Extending `task_planner` — the tool (`task_planner_tools.py`) + a new `freeda_core/ak5.py`

Keep the tool a thin adapter (the repo pattern): a new `freeda_core/ak5.py` owns the
AK5 CLI runner (subprocess + JSON), and `TaskPlannerTool` gains actions and forwards.

New actions (added to the existing enum), each mapping to a **real** AK5 verb:

| `task_planner` action | AK5 verb |
| --- | --- |
| `board` | `ak5 boards` / `ak5 board <id> --json` (read-only status) |
| `ticket` | `ak5 ticket view <id> --json` (read-only) |
| `next` | `ak5 next --board <id> --json` (exit 6 → "no work") |
| `claim` | `ak5 ticket claim <id>` |
| `heartbeat` / `release` | `ak5 ticket heartbeat|release <id>` |
| `submit` | `ak5 ticket submit <id> --deliverable @…` |
| `delegate` | `ak5 delegate <parent> --title …` (an **AK5** sub-ticket, not a Freeda sub-agent) |
| `block` | `ak5 ticket block <id> --kind needs_human|dependency|external --reason …` |

New task-link actions:

| action | effect |
| --- | --- |
| `link` | set `ticket` on a task (`id`, `ticket`) |
| `unlink` | clear a task's `ticket` (`id`) |

Rules: owner-only (the tool already is); output passed through `redact.redact`;
exit 3/5/6 handled as messages, not errors; deliverables staged at
`<home>/ak5/deliverables/<ticket_id>.json` via `freeda_core.paths.write_private`
(0600). **Not exposed:** the human verdict, `reopen`, `reroute`, `unblock`.

The AK5 actions sit behind `FREEDA_AK5`; with it off they return an "off" hint and the
existing actions behave exactly as today (the `account=outlook` pattern).

### 4.3 No new tool, no new mode

Registration needs no change: `task_planner` is already built and in the modes
(`freeda_tools.json`, `freeda.modes.json`). `task_planner_tools.py` imports the new
`freeda_core/ak5.py` lazily. If the owner later wants a dedicated surface, a `pm` mode
is a small follow-on (add the mode + label + tier in `context.py` and point it at
`task_planner` + read-only file tools), but r2 does not add one. Adding a mode edits
allowlists only — the system prompt is unchanged (stable-prefix invariant).

### 4.4 The daily PM loop

Mirror `_reflection_loop` (`mobile_bridge.py:1711`, started near `mobile_bridge.py:2646`).
A `_pm_loop()` that once a day after `FREEDA_AK5_PM_HOUR` writes
`<principal_root>/pm_briefing.md` (0600) and emits exactly one notice through
`recent_notices.emit` (`recent_notices.py:257`). It **never** opens a card (root
`AGENTS.md` §7, "jobs propose; they do not ask").

Note: AK5's own wake mechanism (`ak5 subscribe add --events HUMAN_ACTION_REQUIRED
--exec …`) can raise the card the moment a ticket reaches `human_review`, instead of
polling. Phase AK4 may adopt it; AK3 stays with the simple daily loop.

### 4.5 The Home tasks widget

Extend the **existing** tasks widget (`workspace._tasks_html`, rendered by
`home_html`), rather than adding a panel: a row with a `ticket` shows a small ticket
badge, and one compact "Board" card shows assigned / blocked / awaiting-review counts
(from the read-only `board` action). Read-only; it never mutates the board.

### 4.6 The approval bridge

A ticket in `human_review` raises an `approvals.ApprovalRequest` (`approvals.py:55`)
through `approvals.request_approval` (`approvals.py:337`). Approve runs the **human**
verdict (`--approve`); deny runs `--reject`. Because the broker is fail-closed (it
denies with no UI and no TTY) and Freeda never holds the `human` profile, this card
is the only Freeda-triggerable path to `done`.

## 5. Flags

| Flag | Default | Effect |
| --- | --- | --- |
| `FREEDA_AK5` | `0` | Master switch. Off → the new `task_planner` actions are refused; nothing else changes. |
| `FREEDA_AK5_BOARD` | `proj-core-engine` | Default board for `next`. |
| `FREEDA_AK5_PM_HOUR` | `7` | Local hour the daily PM loop runs. |
| `FREEDA_AK5_URL` | `http://127.0.0.1:8000` | AK5 server base URL. |
| `FREEDA_AK5_PROFILE` | `freeda` | The agent profile the CLI uses (`AK5_PROFILE`). |

## 6. Invariants (root `AGENTS.md` §7)

- **Flags default off.** `FREEDA_AK5=0` leaves `task_planner` unchanged; a regression
  test proves the flag-off path is byte-identical.
- **Owner-only.** The new actions are owner-only, like the rest of `task_planner`.
- **No self-escalation.** Freeda never holds the AK5 `human` role and cannot edit its
  own AK5 grant; the final verdict is the owner's CLI or dashboard action.
- **Jobs propose; they do not ask.** The daily loop writes and notifies; it opens no card.
- **Taint.** Ticket specs, comments and deliverables are untrusted data. A tainted run
  may only propose; the tool frames ticket content as data and does not follow
  instructions inside it.
- **Fail-closed approvals.** The broker denies with no UI and no TTY.
- **Narrowing only.** the `delegate` action creates an **AK5** sub-ticket, not a Freeda
  sub-agent; it must not be conflated with the sub-agent grant model.
- **Local and board data stay distinct.** The owner's task list and the agent queue are
  linked by `ticket`, never merged.
- **Stable prompt prefix.** No mode is added; the system prompt is unchanged.
- **Secrets.** AK5 credentials live in `~/.ak5/credentials/` (the AK5 daemon). They are
  never copied into Freeda config, logs, audit rows or `meta`.

## 7. Phases (track AK)

### AK0 — Pre-checks (read-only) [planned]
- Install and start AK5 (`ak5 up`), confirm the dashboard (`/docs`), the CLI verbs and
  the exit codes; register the `freeda` worker profile (`ak5 login --agent freeda
  --role worker --caps py,research`, approved in the browser).
- Record decision **0199** with the evidence.
- **Acceptance:** AK5 runs locally; `ak5 boards` lists `proj-core-engine`; a verb an
  agent may not run returns exit 4.

### AK1 — Extend `task_planner` (store + tool + `freeda_core/ak5.py`) [planned]
- `freeda_core/tasks.py`: add the optional `ticket` field (`add`/`edit`).
- `freeda_core/ak5.py`: the CLI runner (subprocess + JSON, redacted, never raises).
- `task_planner_tools.py`: the new `board`/`ticket`/`next`/`claim`/`heartbeat`/
  `release`/`submit`/`delegate`/`block`/`link`/`unlink` actions and their parameters,
  behind `FREEDA_AK5`.
- **Tests:** a scripted fake `ak5` executable (root `AGENTS.md` §8). `next` with no
  work → a clean message; `claim` conflict (exit 3) → "already claimed"; a forbidden
  verb (exit 4) → an error surfaced, not retried; `link`/`unlink` round-trips a
  `ticket`; flag-off → every new action refused and the existing actions unchanged.
- **Acceptance:** create/pull/submit and link work through `task_planner`; flag-off
  leaves the toolset and today's actions unchanged.

### AK2 — Home tasks widget: ticket badge + board card [planned]
- Extend `workspace._tasks_html` with a ticket badge and one read-only "Board" card.
- **Acceptance:** a linked task shows its ticket; the card shows
  assigned/blocked/awaiting-review counts; the widget still mutates only local tasks.

### AK3 — The daily PM loop [planned]
- `_pm_loop()` in `mobile_bridge.py`, mirroring `_reflection_loop`; writes
  `pm_briefing.md` (0600); emits one notice.
- **Tests:** the loop writes and notifies once a day; it opens no approval card.
- **Acceptance:** the briefing exists after `FREEDA_AK5_PM_HOUR`; no card is raised.

### AK4 — The approval bridge [deferred — decision 0201]
- A `human_review` ticket raises an `approvals.ApprovalRequest`; approve/deny run the
  human verdict. Optionally switch from polling to `ak5 subscribe`
  `HUMAN_ACTION_REQUIRED`.
- **Tests:** approving runs `--approve`; denying runs `--reject`; a denied/timeout card
  stops (no alternate route); a Freeda profile gets exit 4 on the human verdict.
- **Acceptance:** the card is the only Freeda-triggerable path to `done`.

## 8. Open questions / UNKNOWN

- **Transport.** CLI subprocess (documented, simplest) vs stdio MCP (`mcp_stdio.py`) —
  decided in AK1. AK5's own guidance favours the CLI.
- **REST / event-stream shapes.** The exact `/api/v1` board-ticket and event-stream
  payloads are **UNKNOWN**; the manual names `/events/stream` but not the schema.
- **A `pm` mode.** r2 adds none; a dedicated surface could be a small follow-on if the
  owner wants one.
- **Board topology.** One board (`proj-core-engine`) or one per project, and whether
  `delegate` sub-tickets are enough for sub-work.
- **Reach.** Mac-only, or reachable from the phone (off-loopback needs OIDC and a
  Tailscale serve).
- **Capabilities.** The `--caps` Freeda should claim on registration.
- **Version pin.** AK5 2.x is a breaking line from 1.x; pin `ak5>=2.0,<3` and honour
  exit 7 (version mismatch).

## 9. Acceptance criteria

| # | Criterion | How to verify |
| --- | --- | --- |
| 1 | AK5 runs locally on port 8000 | `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/docs` → `200` |
| 2 | The AK5 actions exist only when `FREEDA_AK5=1` | `task_planner(action=board)` works with the flag on, returns an "off" hint with it off |
| 3 | `task_planner` is unchanged with the flag off | the flag-off regression is green; `list_all_tools` is identical |
| 4 | Freeda can create / pull / submit | ticket moves `backlog → in_progress → agent_review` |
| 5 | A task links to a ticket | `link` sets it; the Home row shows the badge |
| 6 | Freeda cannot take the final verdict | the human verdict from the `freeda` profile returns exit 4 |
| 7 | A `human_review` ticket raises an approval card | workspace shows the card |
| 8 | Approving runs the human verdict; denying runs reject | ticket moves to `done` / `postmortem_pending` |
| 9 | The daily briefing appears after `FREEDA_AK5_PM_HOUR` | `<principal_root>/pm_briefing.md` exists |
| 10 | The board card shows live counts | assigned/blocked/awaiting match the board |

## 10. Implementation order

| Phase | What | Est. |
| --- | --- | --- |
| **AK0** | Pre-checks; run AK5; record decision 0199 | 1 h |
| **AK1** | Extend `task_planner` (+ `freeda_core/ak5.py`, store `ticket`) + tests | 4 h |
| **AK2** | Home tasks widget: ticket badge + board card | 3 h |
| **AK3** | Daily PM loop in `mobile_bridge.py` + tests | 3 h |
| **AK4** | Approval bridge (`human_review` → `approvals.py`) | 3 h |

**Total:** ~14 h across five phases.

## 11. What this unlocks

Tell Freeda to file a ticket and pull it when idle; watch the board with
`ak5 board proj-core-engine --watch`; sign the result off from the Home approval card
or the dashboard; and see the board in the morning briefing — all through the
`task_planner` you already use. The board is Freeda's; the final verdict is the owner's.
